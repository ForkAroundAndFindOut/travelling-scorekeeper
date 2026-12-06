"""Loopback-only FastAPI app for the synthetic discovery demo and test suite."""

import os
import sqlite3
from pathlib import Path
from tempfile import gettempdir

from fastapi import FastAPI

from backend.api.discovery.router import create_router as discovery_router
from backend.api.origins.router import LookupCandidate, create_router as origins_router
from backend.api.pins.router import create_router as pins_router
from backend.pins.store import DDL, SqlSavedItems
from fixture_catalog import CATALOG


class FixtureLookup:
    attribution = "Synthetic origin lookup fixture"
    attribution_url = None
    retention_ref = "synthetic-w3-origin-1"

    def search(self, query):
        choices = [
            ("Home · Raleigh", "Raleigh, NC", 35.79, -78.65, "America/New_York"),
            ("12 Fixture Street", "Raleigh, NC", 35.795, -78.66, "America/New_York"),
            ("Chicago base", "Chicago, IL", 41.88, -87.63, "America/Chicago"),
            ("London base", "London, UK", 51.507, -0.128, "Europe/London"),
        ]
        return [
            LookupCandidate(label=name, locality=locality, point={"latitude": lat, "longitude": lon}, timeZones=[zone])
            for name, locality, lat, lon, zone in choices if query.casefold() in f"{name} {locality}".casefold()
        ]

    def zones(self, point):
        if 34 <= point.latitude <= 37 and -81 <= point.longitude <= -77:
            return ["America/New_York"]
        if 41 <= point.latitude <= 43 and -89 <= point.longitude <= -86:
            return ["America/Chicago"]
        if 51 <= point.latitude <= 52 and -1 <= point.longitude <= 1:
            return ["Europe/London"]
        return []


def fixture_app(path, demo=False, lookup=True):
    with sqlite3.connect(path) as connection:
        connection.execute(DDL.replace("CREATE TABLE", "CREATE TABLE IF NOT EXISTS"))
    store = SqlSavedItems(lambda: sqlite3.connect(path))
    geocoder = FixtureLookup() if lookup else None
    api = FastAPI()

    @api.middleware("http")
    async def fixture_auth(request, call_next):
        request.state.principal_id = "synthetic-demo-owner" if demo else request.headers.get("x-fixture-owner")
        return await call_next(request)

    api.include_router(discovery_router(CATALOG), prefix="/api")
    api.include_router(origins_router(store, geocoder, geocoder), prefix="/api")
    api.include_router(pins_router(store, CATALOG), prefix="/api")
    return api


def demo_app():
    path = os.environ.get("W3_FIXTURE_DB", str(Path(gettempdir()) / "w3-discovery-demo.sqlite"))
    return fixture_app(path, demo=True)
