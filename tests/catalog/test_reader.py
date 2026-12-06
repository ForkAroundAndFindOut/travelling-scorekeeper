from dataclasses import replace
from datetime import date
from pathlib import Path
from unittest import TestCase

from backend.catalog.reader import CatalogReader
from backend.catalog.wire import change_model, coverage_model, event_model, venue_model
from backend.ingestion.schedules.fixture import FixtureProvider
from backend.ingestion.schedules.partition import Partition, retrieve
from backend.ingestion.schedules.publication import CanonicalPublisher
from backend.ingestion.schedules.storage import SQLiteStore
from backend.ingestion.schedules.wire import batch_model, receipt_model
from backend.venues.resolver import stable_id


FIXTURE = Path(__file__).resolve().parents[1] / "ingestion" / "fixtures" / "synthetic-schedules.json"
SCOPE = Partition("ncaa-mbb", "2027", "regular", date(2026, 12, 3), date(2026, 12, 7))
CLOCK = "2026-12-03T20:00:00Z"
REGION = (-80, 34, -77, 37)


class CatalogTest(TestCase):
    def setUp(self):
        self.store = SQLiteStore(":memory:")
        self.addCleanup(self.store.close)
        self.provider = FixtureProvider(FIXTURE)
        self.batch = retrieve(self.provider, SCOPE)
        self.publisher = CanonicalPublisher(self.store)
        self.receipt = self.publisher.publish(self.provider, SCOPE, self.batch, retrieved_at=CLOCK,
                                              reference=self.provider.reference(SCOPE))
        self.reader = CatalogReader(self.store)

    def test_filters_and_counts_before_pagination(self):
        filters = {
            "fromUtc": "2026-12-05T00:00:00Z", "untilUtc": "2026-12-06T00:00:00Z",
            "localDateFrom": "2026-12-06", "localDateThrough": "2026-12-06",
            "sportIds": ["basketball"], "leagueIds": ["ncaa-mbb"], "teamIds": ["synthetic-b"],
        }
        origin = {"latitude": 36.001, "longitude": -78.9}
        page1 = self.reader.search(filters, origin=origin, limit=1)
        self.assertEqual((page1["matchingEventCount"], page1["matchingVenueCount"]), (3, 2))
        self.assertEqual(page1["groups"][0]["eventCount"], 2)
        self.assertEqual(page1["groups"][0]["distanceMeters"], 0)
        self.assertEqual(page1["unlocatedEventCount"], 1)
        self.assertIsNone(page1["unlocatedEvents"][0]["venueId"])
        page2 = self.reader.search(filters, origin=origin, limit=1, cursor=page1["nextCursor"])
        self.assertEqual((page2["matchingEventCount"], page2["matchingVenueCount"]), (3, 2))
        self.assertEqual(page2["groups"][0]["venue"]["country"], "GB")
        self.assertTrue(page2["groups"][0]["events"][0]["neutralSite"])
        regional = self.reader.search(filters, bbox=REGION)
        self.assertEqual((regional["matchingEventCount"], regional["matchingVenueCount"]), (2, 1))
        self.assertEqual(regional["unlocatedEventCount"], 1)
        missing_local = self.reader.search({k: v for k, v in filters.items() if not k.startswith("localDate")})
        self.assertEqual(missing_local["matchingEventCount"], 2)
        self.assertEqual(self.reader.search({**filters, "teamIds": ["synthetic-missing"]})["matchingEventCount"], 0)
        with self.assertRaises(ValueError):
            self.reader.search(filters, bbox=REGION, cursor=page1["nextCursor"], limit=1)

    def test_required_off_screen_and_unlocated_have_distinct_results(self):
        with self.store.transaction() as state:
            identifiers = {e["name"]: e["id"] for e in state.all("event")}
        required = [{"eventId": identifiers["Synthetic Neutral London Fixture"]},
                    {"eventId": identifiers["Synthetic Venue Pending"]}, {"eventId": "synthetic-missing"}]
        lookup = self.reader.get_events(required)
        self.assertEqual(len(lookup["items"]), 2)
        self.assertEqual(lookup["missingRefs"], [required[-1]])
        snapshot = self.reader.candidate_snapshot({"bbox": REGION}, {}, required, as_of=CLOCK)
        candidates = {row["ref"]["eventId"]: row for row in snapshot["candidates"]}
        self.assertTrue(candidates[required[0]["eventId"]]["required"])
        self.assertEqual(candidates[required[0]["eventId"]]["venue"]["country"], "GB")
        excluded = {row["ref"]["eventId"]: row for row in snapshot["excluded"]}
        self.assertEqual(excluded[required[1]["eventId"]]["reason"], "unresolved_venue")
        self.assertEqual(excluded[required[2]["eventId"]]["reason"], "missing_ref")
        before_import = self.reader.candidate_snapshot(
            {"bbox": REGION}, {}, required[:1], as_of="2026-12-03T19:59:59Z",
        )
        self.assertEqual(before_import["excluded"][0]["reason"], "missing_ref")

    def test_v1_projections_validate(self):
        batch = batch_model(self.provider, SCOPE, self.batch, CLOCK)
        self.assertEqual(batch.received_count, 6)
        self.assertEqual(receipt_model(self.receipt).revisions, 4)
        with self.store.transaction() as state:
            for event in state.all("event"):
                self.assertEqual(event_model(event).revision, 1)
            for venue in state.all("venue"):
                self.assertEqual(venue_model(venue).coordinate_version, 1)
            for notice in state.all("catalog_notice"):
                self.assertEqual(change_model(notice).new_version, 1)
            coverage, = state.all("catalog_coverage")
            checkpoint, = state.all("checkpoint")
        model = coverage_model(coverage, checkpoint=checkpoint, clock=CLOCK, refresh_seconds=21600)
        self.assertEqual((model.published_count, model.venue_point_count, model.confirmed_start_count), (4, 3, 3))

    def test_independent_distinct_venue_denominator(self):
        reference = self.provider.reference(SCOPE)
        for row, independent in zip(reference["entries"],
                                    ("synthetic-arena", "synthetic-arena", "synthetic-london", "synthetic-missing-venue")):
            row["canonicalVenueId"] = stable_id("venue", self.provider.source_id, independent)
        self.publisher.publish(self.provider, SCOPE, self.batch, retrieved_at="2026-12-04T20:00:00Z",
                               reference=reference)
        coverage, = self.reader.search()["coverage"]
        self.assertEqual(coverage["publishedCount"], 4)
        self.assertEqual(coverage["venueIdentityCount"], 3)
        self.assertEqual((coverage["matchedVenueCount"], coverage["independentVenueCount"]), (2, 3))

    def test_golf_selection_filters_on_session_and_requires_session_id(self):
        scope = Partition("pga", "2026", "regular", SCOPE.start, SCOPE.until)
        row = {
            **self.batch.events[0], "sourceEventId": "synthetic-tournament", "sportId": "golf", "leagueId": "pga",
            "seasonId": "2026", "competitionIds": ["pga"], "eventKind": "tournament",
            "name": "Synthetic tournament", "localDateThrough": "2026-12-06", "endUtc": "2026-12-06T18:00:00Z",
            "sessions": [
                {"sourceSessionId": "synthetic-round-1", "startUtc": "2026-12-05T12:00:00Z", "timeConfidence": "confirmed"},
                {"sourceSessionId": "synthetic-round-2", "startUtc": "2026-12-06T12:00:00Z", "timeConfidence": "confirmed"},
            ],
        }
        self.publisher.publish(self.provider, scope, replace(self.batch, events=(row,)), retrieved_at=CLOCK)
        event_id = stable_id("event", self.provider.source_id, row["sourceEventId"])
        self.assertEqual(self.reader.get_events([{"eventId": event_id}])["missingRefs"], [{"eventId": event_id}])
        snapshot = self.reader.candidate_snapshot(
            {}, {"sportIds": ["golf"], "fromUtc": "2026-12-06T00:00:00Z", "untilUtc": "2026-12-07T00:00:00Z"},
            [], as_of=CLOCK,
        )
        candidate, = snapshot["candidates"]
        self.assertEqual(candidate["session"]["id"], stable_id("session", event_id, "synthetic-round-2"))
        self.assertEqual(candidate["session"]["localDate"], "2026-12-06")
