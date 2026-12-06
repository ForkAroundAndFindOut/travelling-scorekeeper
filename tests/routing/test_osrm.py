"""Synthetic OSRM transport vectors. No endpoint or OSM extract is contacted."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
import os
from threading import Event
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from psycopg import connect

from backend.api.routing.routes import create_router
from backend.routing.matrix.models import Coverage, Point, TravelPair
from backend.routing.matrix.postgres import PostgresEstimateCache
from backend.routing.matrix.service import TravelEstimator
from backend.routing.matrix.wire import write_point
from backend.routing.providers.osrm import Osrm

NOW = datetime(2026, 6, 1, tzinfo=timezone.utc)
A = Point(35, -79, "1", "synthetic-a")
B = Point(35, -78, "1", "synthetic-b")
BAD = Point(35, -77, "1", "synthetic-snap")
NO_PATH = Point(35, -76, "1", "synthetic-disconnected")
OUTSIDE = Point(30, -76, "1", "synthetic-outside")
RING = Coverage(((-80, 34), (-75, 34), (-75, 36), (-80, 36), (-80, 34)))
AB = TravelPair(A, B)
BA = TravelPair(B, A)


class SyntheticOSRM:
    def __init__(self):
        self.calls = []
        self.down = False
        self.mismatch = False
        self.poison_table = False

    @staticmethod
    def snap(coord):
        return (coord[0], coord[1] + 0.001)

    @staticmethod
    def pair(origin, destination):
        if NO_PATH.coordinates in (origin, destination) and origin != destination:
            return None, None
        if origin == destination:
            return 0, 0
        return (650.4, 4800.5) if origin < destination else (820.0, 5240.0)

    def __call__(self, url, timeout):
        parsed = urlsplit(url)
        _, service, version, profile, coords = parsed.path.split("/")
        assert (version, profile) == ("v1", "driving")
        coordinates = [tuple(map(float, point.split(","))) for point in coords.split(";")]
        query = parse_qs(parsed.query)
        self.calls.append(service)
        if self.down:
            raise TimeoutError
        if service == "nearest":
            point = coordinates[0]
            return {"code": "Ok", "waypoints": [{
                "location": self.snap(point), "distance": 5000 if point == BAD.coordinates else 100,
                "hint": str(point),
            }]}
        assert query["hints"][0].split(";") == list(map(str, coordinates))
        if service == "table":
            assert query["annotations"] == ["duration,distance"]
            assert "fallback_speed" not in query
            if self.poison_table and NO_PATH.coordinates in coordinates:
                return {"code": "NoSegment"}
            origins, ends = [[coordinates[int(i)] for i in query[key][0].split(";")]
                             for key in ("sources", "destinations")]
            matrix = [[self.pair(a, b) for b in ends] for a in origins]
            return {"code": "Ok", "durations": [[x[0] for x in row] for row in matrix],
                    "distances": [[x[1] for x in row] for row in matrix],
                    "sources": [{"location": self.snap(a)} for a in origins],
                    "destinations": [{"location": self.snap(b)} for b in ends]}
        assert service == "route"
        seconds, meters = self.pair(*coordinates)
        if seconds is None:
            return {"code": "NoRoute"}
        return {"code": "Ok", "routes": [{
            "duration": seconds + (5 if self.mismatch else 0), "distance": meters,
            "geometry": {"type": "LineString", "coordinates": list(map(self.snap, coordinates))},
        }], "waypoints": [{"location": self.snap(point)} for point in coordinates]}


def service(request, version="synthetic-osrm-v1"):
    return TravelEstimator(Osrm("http://fixture.invalid", version, request=request), RING, clock=lambda: NOW)


def test_directed_mixed_table_and_geometry_parity():
    transport = SyntheticOSRM()
    roads = service(transport)
    pairs = (AB, TravelPair(B, BAD), TravelPair(A, OUTSIDE), TravelPair(A, NO_PATH), BA, TravelPair(A, A), AB)
    forward, bad, outside, disconnected, reverse, zero, repeated = roads.estimate(pairs, "synthetic-osrm-v1")
    assert (forward.base_seconds, forward.base_meters) == (650, 4801)
    assert (reverse.base_seconds, reverse.base_meters) == (820, 5240)
    assert (bad.status, bad.reason) == ("out_of_coverage", "SNAP_TOO_FAR")
    assert outside.reason == "OUTSIDE_SERVICE_POLYGON"
    assert disconnected.status == "no_route"
    assert (zero.base_seconds, zero.base_meters, zero.source) == (0, 0, "same_location")
    assert forward is repeated
    assert transport.calls.count("table") == 1
    assert transport.calls.count("nearest") == 4
    selected = roads.geometry([A, B, A, BAD], "synthetic-osrm-v1")
    assert [edge.status for edge in selected] == ["ok", "ok", "out_of_coverage"]
    assert selected[0].geojson["coordinates"] == list(reversed(selected[1].geojson["coordinates"]))
    assert selected[1].estimate is reverse
    transport.mismatch = True
    edge = roads.geometry([A, B], "synthetic-osrm-v1")[0]
    assert (edge.status, edge.reason, edge.geojson) == ("unavailable", "TABLE_ROUTE_MISMATCH", None)


def test_late_snap_failure_isolated_from_healthy_pair():
    transport = SyntheticOSRM()
    transport.poison_table = True
    roads = service(transport)
    good, bad, reverse = roads.estimate([AB, TravelPair(A, NO_PATH), BA], "synthetic-osrm-v1")
    assert [item.status for item in (good, bad, reverse)] == ["ok", "out_of_coverage", "ok"]
    assert transport.calls.count("table") > 1


def test_version_and_coordinate_change_and_unavailable_recover():
    transport = SyntheticOSRM()
    roads = service(transport)
    assert roads.estimate([AB], "wrong-version")[0].reason == "NETWORK_VERSION_UNAVAILABLE"
    assert transport.calls == []
    assert roads.estimate([AB], "synthetic-osrm-v1")[0].status == "ok"
    transport.down = True
    changed = TravelPair(replace(A, coordinate_version="2"), B)
    assert roads.estimate([changed], "synthetic-osrm-v1")[0].status == "unavailable"
    assert roads.estimate([AB], "synthetic-osrm-v1")[0].status == "ok"
    assert roads.geometry([A, B], "synthetic-osrm-v1")[0].status == "unavailable"
    transport.down = False
    assert roads.estimate([changed], "synthetic-osrm-v1")[0].status == "ok"
    new = service(transport, version="another-synthetic-graph")
    assert new.estimate([AB], "another-synthetic-graph")[0].network_version == "another-synthetic-graph"


def test_concurrent_equivalent_requests_only_calculate_once():
    transport = SyntheticOSRM()
    entered = Event()
    proceed = Event()

    def gated(url, timeout):
        entered.set()
        assert proceed.wait(5)
        return transport(url, timeout)

    roads = service(gated)
    with ThreadPoolExecutor(max_workers=2) as pool:
        one = pool.submit(roads.estimate, [AB], "synthetic-osrm-v1")
        assert entered.wait(5)
        two = pool.submit(roads.estimate, [AB, AB], "synthetic-osrm-v1")
        proceed.set()
        first, second = one.result(timeout=5), two.result(timeout=5)
    assert first[0] is second[0] is second[1]
    assert transport.calls.count("table") == 1


def test_router_v1_wire_models():
    def point(item):
        return {"id": item.id, "coordinateVersion": 1,
                "point": {"latitude": item.latitude, "longitude": item.longitude}}

    request = {"networkVersion": "synthetic-osrm-v1",
               "pairs": [{"origin": point(A), "destination": point(B)}]}
    app = FastAPI()
    app.include_router(create_router(service(SyntheticOSRM())))
    with TestClient(app) as client:
        response = client.post("/routes/estimate", json=request)
        assert response.status_code == 200
        assert response.json()["estimates"][0]["durationSeconds"] == 650
        geometry = client.post("/routes/geometry", json=request)
        assert geometry.status_code == 200
        assert geometry.json()["legs"][0]["geojson"]["type"] == "LineString"
        request["pairs"][0]["origin"]["point"]["latitude"] = 100
        assert client.post("/routes/estimate", json=request).status_code == 422


def test_durable_cache_preserves_utc_in_the_estimate_response():
    dsn = os.environ.get("SCOREKEEPER_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set SCOREKEEPER_TEST_DATABASE_URL to a migrated scratch PostgreSQL instance")
    dsn = dsn.replace("postgresql+psycopg:", "postgresql:", 1)

    def pacific_connection():
        return connect(dsn, options="-c timezone=America/Los_Angeles")

    version = f"synthetic-postgres-{uuid4()}"
    transport = SyntheticOSRM()
    provider = Osrm("http://fixture.invalid", version, request=transport)
    roads = TravelEstimator(provider, RING, cache=PostgresEstimateCache(pacific_connection), clock=lambda: NOW)
    request = {"networkVersion": version, "pairs": [{
        "origin": write_point(A).model_dump(mode="json", by_alias=True),
        "destination": write_point(B).model_dump(mode="json", by_alias=True),
    }]}
    app = FastAPI()
    app.include_router(create_router(roads))
    try:
        with TestClient(app) as client:
            cold = client.post("/routes/estimate", json=request)
            warm = client.post("/routes/estimate", json=request)
        assert cold.status_code == warm.status_code == 200
        assert cold.json() == warm.json()
        assert warm.json()["estimates"][0]["calculatedAt"] == "2026-06-01T00:00:00Z"
        assert transport.calls.count("table") == 1
    finally:
        with pacific_connection() as connection:
            connection.execute("DELETE FROM routing_travel_edge WHERE network_version = %s", (version,))
