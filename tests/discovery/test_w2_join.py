"""Run when the released W2 source and its synthetic fixture are available."""

import os
from dataclasses import replace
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
from backend.platform import synthetic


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
        radius = filters.model_copy(update={"radiusMiles": 1, "includeUnlocated": False})
        near = reader.search(radius, None, point, None, 1, "events")
        assert (near.totalEvents, near.totalVenues, near.totalUnlocated) == (2, 1, 0)
        assert near.mapVenues[0].eventCount == 2 and near.nextCursor
        assert near.events[0].event.id in near.mapVenues[0].eventIds
        assert not near.unlocated
        with pytest.raises(InvalidCursor):
            reader.search(filters, None, point, near.nextCursor, 1, "events")
        second = reader.search(filters, None, point, page.nextCursor, 1, "venues")
        overseas = second.venues[0].venue
        assert overseas.timeZone == "Europe/London"
        detail = reader.get_venue(overseas.id, filters)
        assert detail is not None and detail.events[0].neutral and detail.events[0].revision == 1
        untimed_not_requested = reader.search(SearchFilters(), None, point, None, 100, "events")
        assert all(row.event.startUtc for row in untimed_not_requested.events + untimed_not_requested.unlocated)
        with pytest.raises(InvalidCursor):
            reader.search(filters, (-80, 34, -77, 37), point, page.nextCursor, 1, "venues")

        clock = "2026-12-07T00:00:00Z"
        archived = reader.search(SearchFilters(), None, point, None, 100, "events")
        assert (archived.totalEvents, archived.totalVenues, archived.totalUnlocated) == (0, 0, 0)
        assert not archived.mapVenues
        assert not reader.get_venue(overseas.id, filters).events
        assert not reader.get_event(detail.events[0].id).event.planningAvailable
        assert not reader.data_health().unresolvedEvents
    finally:
        store.close()


def test_w2_alias_matches_located_unresolved_and_optimizer_candidates():
    root = Path(os.environ.get("W3_W2_FIXTURE_ROOT", Path(__file__).resolve().parents[2]))
    provider = FixtureProvider(root / "tests" / "ingestion" / "fixtures" / "synthetic-schedules.json")
    scope = Partition("ncaa-mbb", "2027", "regular", date(2026, 12, 3), date(2026, 12, 7))
    alias = "synthetic-companion-competition"
    batch = retrieve(provider, scope)
    aliased = {"synthetic-01", "synthetic-04"}
    events = tuple(
        {**event, "competitionIds": [*event["competitionIds"], alias]}
        if event["sourceEventId"] in aliased else event for event in batch.events
    )
    store = SQLiteStore(":memory:")
    try:
        publisher = CanonicalPublisher(store)
        synthetic.seed(publisher)
        publisher.publish(provider, scope, replace(batch, events=events), retrieved_at=synthetic.CLOCK,
                          reference=provider.reference(scope))
        reader = CatalogReader(store)
        catalog = create_w2_catalog(
            reader, clock=lambda: synthetic.CLOCK,
            road_coverage=lambda: RoadCoverage(status="unavailable", description="Synthetic road service offline"),
        )
        filters = SearchFilters(leagueIds=[alias, "synthetic-football"])
        page = catalog.search(filters, None, None, None, 1, "events")
        assert (page.totalEvents, page.totalVenues, page.totalUnlocated) == (2, 2, 1)
        assert [row.event.name for row in page.unlocated] == ["Synthetic Venue Pending"]
        reordered = SearchFilters(leagueId=alias, leagueIds=["synthetic-football", alias])
        second = catalog.search(reordered, None, None, page.nextCursor, 1, "events")
        assert {page.events[0].event.name, second.events[0].event.name} == {
            "Synthetic Arena Game 1", "Synthetic Raleigh Football",
        }
        with pytest.raises(InvalidCursor):
            catalog.search(SearchFilters(leagueId=alias), None, None, page.nextCursor, 1, "events")
        venue_page = catalog.search(filters, None, None, None, 100, "venues")
        assert {row.venue.name for row in venue_page.venues} == {"Synthetic Arena", "Synthetic Raleigh Field"}
        arena = next(row.venue for row in venue_page.venues if row.venue.name == "Synthetic Arena")
        assert [event.name for event in catalog.get_venue(arena.id, filters).events] == ["Synthetic Arena Game 1"]
        covered = catalog.search(SearchFilters(leagueIds=["ncaa-mbb", "synthetic-football"]),
                                 None, None, None, 100, "events").coverage
        assert {row.leagueId for row in covered} == {"ncaa-mbb", "synthetic-football"}
        assert {row.leagueId for row in catalog.data_health().coverage} == {
            "ncaa-mbb", "synthetic-football", "synthetic-basketball",
        }

        snapshot = reader.candidate_snapshot({}, {"leagueIds": list(filters.leagueIds)}, [], as_of=synthetic.CLOCK)
        assert {item["event"]["name"] for item in snapshot["candidates"]} == {
            "Synthetic Arena Game 1", "Synthetic Raleigh Football",
        }
        assert [item["reason"] for item in snapshot["excluded"]] == ["unresolved_venue"]
    finally:
        store.close()
