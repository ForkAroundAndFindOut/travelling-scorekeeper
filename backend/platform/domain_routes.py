import json
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Request

from backend.api.finance import create_router as finance_router
from backend.api.discovery import models as discovery_models
from backend.api.discovery.router import create_router as discovery_router
from backend.api.discovery.w2 import create_w2_catalog
from backend.api.itineraries import create_router as itinerary_router
from backend.api.optimization import create_router as optimization_router
from backend.api.origins.router import create_router as origin_router
from backend.api.pins.router import create_router as pin_router
from backend.api.routing.routes import create_router as routing_router
from backend.catalog.integration import CATALOG_CHANGE_TOPIC, create_services
from backend.finance.repository import SqlFinanceRepository
from backend.itineraries.platform import (
    ASSESSMENT_KIND, FINANCE_TOPIC, assessment_handler, catalog_handler, create_service, finance_handler,
)
from backend.optimization.jobs import JOB_KIND
from backend.optimization.platform import PlatformQueue
from backend.pins.store import SqlSavedItems
from backend.platform_queue import record_notice
from backend.platform_queue.records import payload_fingerprint
from backend.routing.matrix.models import Coverage
from backend.routing.matrix.postgres import PostgresEstimateCache
from backend.routing.matrix.service import TravelEstimator
from backend.routing.providers.brouter import BRouter
from backend.routing.providers.osrm import Osrm

from .config import Settings
from .itinerary_assessor import ItineraryAssessor
from .optimizer_bridge import build_optimizer
from .optimizer_runtime import itinerary_results, itinerary_search, optimization_finance
from .route_builder import create_router as route_builder_router
from . import synthetic


@dataclass(frozen=True)
class RuntimeServices:
    routers: tuple
    jobs: dict = field(default_factory=dict)
    notices: dict = field(default_factory=dict)
    startup: object | None = None


def principal(request: Request) -> str:
    return request.state.principal_id


def finance_notice(connection, change):
    body = {
        "ownerId": change.owner_id, "resourceKind": change.resource_kind,
        "resourceId": change.resource_id, "version": change.version,
    }
    key = payload_fingerprint(body)
    connection.execute(
        """INSERT INTO platform_outbox (topic, dedupe_id, payload, payload_fingerprint, created_at)
        VALUES ('finance.changed', %s, %s::jsonb, %s, clock_timestamp())
        ON CONFLICT (topic, dedupe_id) DO NOTHING""",
        (key, json.dumps(body), key),
    )


def unavailable(_url, _timeout):
    raise OSError("No road network is configured")


def make_estimator(settings: Settings, connect=None) -> TravelEstimator:
    if settings.mode == "fixture" and not settings.osrm_network_version:
        return synthetic.make_estimator()
    if settings.osrm_url and settings.osrm_network_version and settings.osrm_coverage_file:
        polygon = json.loads(Path(settings.osrm_coverage_file).read_text(encoding="utf-8"))
        if polygon["type"] != "Polygon" or len(polygon["coordinates"]) != 1:
            raise ValueError("OSRM coverage must be one GeoJSON Polygon with no holes")
        coverage = Coverage(tuple(map(tuple, polygon["coordinates"][0])))
        fallback = None
        version = settings.osrm_network_version
        if settings.brouter_url and settings.brouter_network_version:
            fallback = BRouter(settings.brouter_url)
            version = "roads-" + payload_fingerprint({"osrm": version, "brouter": settings.brouter_network_version})
        provider = Osrm(settings.osrm_url, version)
        return TravelEstimator(provider, coverage, cache=PostgresEstimateCache(connect) if connect else None,
                               fallback=fallback)
    provider = Osrm("http://127.0.0.1:5000", "unconfigured", request=unavailable)
    coverage = Coverage(((-180, -90), (180, -90), (180, 90), (-180, 90), (-180, -90)))
    return TravelEstimator(provider, coverage)


class ZoneLookup:
    def __init__(self, reader):
        self.reader = reader

    def zones(self, point):
        zone = self.reader.origin_time_zone(point.model_dump())
        return [zone] if zone else []


def runtime_services(settings: Settings, engine) -> RuntimeServices:
    if engine is None or engine.dialect.name != "postgresql":
        return RuntimeServices((routing_router(make_estimator(settings)),))

    from psycopg import connect

    dsn = engine.url.set(drivername="postgresql").render_as_string(hide_password=False)

    def open_connection():
        return connect(dsn, connect_timeout=3)

    @contextmanager
    def open_road_connection():
        with engine.connect() as connection:
            raw = connection.connection.driver_connection
            with raw.transaction():
                yield raw

    finance = SqlFinanceRepository(open_connection, on_change=finance_notice)
    fixture = settings.mode == "fixture"
    publisher, catalog_reader = create_services(
        engine, record_notice=record_notice, resolve_zone=synthetic.resolve_origin_zone if fixture else None,
    )
    estimator = make_estimator(settings, open_road_connection)
    clock_value = settings.planning_clock or (synthetic.CLOCK if fixture else None)

    def clock():
        return datetime.fromisoformat(clock_value.replace("Z", "+00:00")) if clock_value else datetime.now(timezone.utc)

    optimizer, optimize_job = build_optimizer(
        PlatformQueue(engine), catalog_reader, estimator,
        network_version=estimator.provider.network_version, clock=clock,
        freeze_finance=optimization_finance(finance, fixture=fixture),
        include_geometry=True, schedule_valid_for=None if fixture else timedelta(hours=12),
    )
    assessor = ItineraryAssessor(estimator, clock=clock, preserve_fixture_clock=fixture)
    itinerary = create_service(
        engine, assessor,
        results=itinerary_results(optimizer), optimize=itinerary_search(optimizer),
    )

    def road_coverage():
        if estimator.provider.network_version == synthetic.NETWORK_VERSION:
            return discovery_models.RoadCoverage(
                status="available", networkVersion=synthetic.NETWORK_VERSION, description=synthetic.ROAD_DESCRIPTION,
            )
        if estimator.fallback is not None:
            return discovery_models.RoadCoverage(
                status="available", networkVersion=estimator.provider.network_version,
                description="U.S. road routing from OpenStreetMap. Individual connections are checked for each trip.",
            )
        version = settings.osrm_network_version
        if version and settings.osrm_url and settings.osrm_coverage_file:
            return discovery_models.RoadCoverage(
                status="unknown", networkVersion=version, description="Road graph configured. Estimates verify individual connections.",
            )
        return discovery_models.RoadCoverage(status="unavailable", description="No road graph is configured.")

    discovery = create_w2_catalog(catalog_reader, road_coverage=road_coverage, clock=lambda: clock().isoformat())
    saved_items = SqlSavedItems(open_connection, placeholder="%s")
    workspace = APIRouter()

    @workspace.get("/workspace/options")
    def options():
        all_sports, leagues, teams = {}, {}, {}
        league_labels = {
            "ncaa-fbs": "NCAA FBS football", "ncaa-fcs": "NCAA FCS football",
            "ncaa-mbb": "NCAA Division I men's basketball",
        }
        for event in catalog_reader.health_facts()["events"]:
            sport = event["sportId"]
            league = event["leagueId"]
            all_sports[sport] = sport.replace("_", " ").title()
            leagues[league] = league_labels.get(league, league)
            for competition in event.get("competitionIds") or ():
                if competition in league_labels:
                    leagues[competition] = league_labels[competition]
            names = event["name"].split(" vs ", 1)
            labels = dict(zip(("away", "home"), names)) if len(names) == 2 else {}
            for participant in event.get("participants") or []:
                identifier = participant.get("teamId")
                if identifier:
                    teams[identifier] = labels.get(participant.get("role"), identifier)

        def choices(items):
            return [{"id": key, "label": label} for key, label in sorted(items.items(), key=lambda row: row[1])]

        return {
            "sports": choices(all_sports), "leagues": choices(leagues), "teams": choices(teams),
            "initialOrigin": {"point": synthetic.RALEIGH, "timeZone": "America/New_York",
                              "name": "Synthetic Raleigh origin", "source": "manual"} if fixture else None,
            "initialAvailability": synthetic.AVAILABILITY if fixture else None,
        }

    routers = (
        routing_router(estimator),
        finance_router(finance, principal),
        discovery_router(discovery),
        pin_router(saved_items, discovery),
        origin_router(saved_items, zone_resolver=ZoneLookup(catalog_reader)),
        itinerary_router(itinerary),
        route_builder_router(engine, assessor),
        optimization_router(optimizer, principal),
        workspace,
    )
    return RuntimeServices(
        routers,
        {ASSESSMENT_KIND: assessment_handler(itinerary), JOB_KIND: optimize_job},
        {CATALOG_CHANGE_TOPIC: catalog_handler(itinerary), FINANCE_TOPIC: finance_handler(itinerary)},
        (lambda: synthetic.seed(publisher)) if fixture and settings.seed_fixtures else None,
    )
