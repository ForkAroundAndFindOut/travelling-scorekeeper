"""Run when the released W2 source and its synthetic fixture are available."""

import os
from datetime import date
from pathlib import Path

import pytest

pytest.importorskip("backend.catalog.discovery")

from backend.api.discovery.catalog import InvalidCursor
from backend.api.discovery.models import Point, RoadCoverage, SearchFilters
from backend.api.discovery.w2 import create_w2_catalog
from backend.catalog.reader import CatalogReader
from backend.ingestion.schedules.fixture import FixtureProvider
from backend.ingestion.schedules.partition import Partition, retrieve
from backend.ingestion.schedules.publication import CanonicalPublisher
from backend.ingestion.schedules.storage import SQLiteStore


def test_w2_publication_through_w3_catalog_port():
    root = Path(os.environ.get("W3_W2_FIXTURE_ROOT", Path(__file__).resolve().parents[2]))
    fixture = root / "tests" / "ingestion" / "fixtures" / "synthetic-schedules.json"
    assert fixture.is_file(), "Point W3_W2_FIXTURE_ROOT at an extracted W2 fixture root."
    clock = "2026-12-03T20:00:00Z"
    scope = Partition("ncaa-mbb", "2027", "regular", date(2026, 12, 3), date(2026, 12, 7))
    store = SQLiteStore(":memory:")
    try:
        provider = FixtureProvider(fixture)
        CanonicalPublisher(store).publish(
            provider, scope, retrieve(provider, scope), retrieved_at=clock, reference=provider.reference(scope),
        )
        reader = create_w2_catalog(
            CatalogReader(store), clock=lambda: clock,
            road_coverage=lambda: RoadCoverage(status="unavailable", description="Synthetic road service offline"),
        )
        filters = SearchFilters.model_validate({
            "fromUtc": "2026-12-05T00:00:00Z", "untilUtc": "2026-12-06T00:00:00Z",
            "localDateFrom": "2026-12-06", "localDateThrough": "2026-12-06",
            "sportId": "basketball", "leagueId": "ncaa-mbb", "teamId": "synthetic-b",
        })
        point = Point(latitude=36.001, longitude=-78.9)
        page = reader.search(filters, None, point, None, 1, "venues")
        assert (page.totalEvents, page.totalVenues, page.totalUnlocated) == (3, 2, 1)
        assert page.mapVenues[0].eventCount == 2 and page.mapVenues[0].distanceMeters == 0
        assert page.mapVenues[0].venue.coordinateVersion == 1
        assert page.unlocated[0].event.venueId is None
        assert page.coverage[0].publishedCount == 4
        assert page.roadCoverage.status == "unavailable"
        second = reader.search(filters, None, point, page.nextCursor, 1, "venues")
        overseas = second.venues[0].venue
        assert overseas.timeZone == "Europe/London"
        detail = reader.get_venue(overseas.id, filters)
        assert detail is not None and detail.events[0].neutral and detail.events[0].revision == 1
        untimed_not_requested = reader.search(SearchFilters(), None, point, None, 100, "events")
        assert all(row.event.startUtc for row in untimed_not_requested.events + untimed_not_requested.unlocated)
        with pytest.raises(InvalidCursor):
            reader.search(filters, (-80, 34, -77, 37), point, page.nextCursor, 1, "venues")
    finally:
        store.close()
