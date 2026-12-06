from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.ingestion.schedules.fixture import FixtureProvider
from backend.ingestion.schedules.partition import Partition, Retrieval, SourcePage, partitions, retrieve
from backend.ingestion.schedules.publication import CanonicalPublisher
from backend.ingestion.schedules.storage import SQLiteStore


FIXTURE = Path(__file__).parent / "fixtures" / "synthetic-schedules.json"
SCOPE = Partition("ncaa-mbb", "2027", "regular", date(2026, 12, 3), date(2026, 12, 7))
FIRST = "2026-12-03T20:00:00Z"
SECOND = "2026-12-04T20:00:00Z"
THIRD = "2026-12-05T20:00:00Z"


class PublishTest(TestCase):
    def setUp(self):
        self.fixture = FixtureProvider(FIXTURE)
        self.batch = retrieve(self.fixture, SCOPE)
        self.reference = self.fixture.reference(SCOPE)
        self.store = SQLiteStore(":memory:")
        self.addCleanup(self.store.close)
        self.publisher = CanonicalPublisher(self.store)

    def publish(self, batch, clock=FIRST, reference=None):
        return self.publisher.publish(self.fixture, SCOPE, batch, retrieved_at=clock, reference=reference)

    def test_replay_partial_failure_and_late_batch_preserve_catalog(self):
        initial = self.publish(self.batch, reference=self.reference)
        self.assertEqual(initial["insertCount"], 4)
        duplicate = self.publish(self.batch, SECOND, self.reference)
        self.assertEqual((duplicate["revisionCount"], duplicate["duplicateCount"]), (0, 4))
        for index, status in enumerate(("capped", "partial", "failed", "complete"), 1):
            failed = self.publish(Retrieval(status), f"2026-12-05T0{index}:00:00Z")
            self.assertEqual(failed["lastGoodAt"], SECOND)
        late = self.publish(self.batch, FIRST, self.reference)
        self.assertEqual(late["status"], "superseded")
        with self.store.transaction() as state:
            self.assertEqual(len(state.all("event")), 4)
            self.assertEqual(len(state.all("catalog_notice")), 4)
            coverage, = state.all("catalog_coverage")
            self.assertEqual(coverage["publicationState"], "verified_populated")
            self.assertEqual(coverage["verifiedAt"], self.reference["verifiedAt"])

    def test_relocation_time_confirmation_and_cancellation_revise_same_event(self):
        self.publish(self.batch, reference=self.reference)
        game = self.batch.events[1]
        changed = {
            **game, "sourceVenueId": "synthetic-london", "startUtc": "2026-12-06T18:00:00Z",
            "endUtc": "2026-12-06T20:00:00Z", "timeConfidence": "confirmed",
            "conditional": False, "sourceUpdatedAt": "2026-12-04T15:00:00Z",
        }
        observations = (self.batch.events[0], changed, *self.batch.events[2:])
        correction = replace(self.batch, events=observations, source_updated_at=changed["sourceUpdatedAt"])
        self.assertEqual(self.publish(correction, SECOND, self.reference)["revisionCount"], 1)
        cancellation = {**changed, "gameStatus": "cancelled", "sourceUpdatedAt": "2026-12-05T15:00:00Z"}
        self.assertEqual(self.publish(replace(correction, events=(cancellation,)), THIRD)["quarantineCount"], 1)
        cancellation["statusEvidence"] = "synthetic:organizer-cancellation"
        revised = self.publish(replace(correction, events=(cancellation,)), "2026-12-05T22:00:00Z")
        self.assertEqual(revised["revisionCount"], 1)
        with self.store.transaction() as state:
            identity = state.get("event_identity", self.fixture.source_id, game["sourceEventId"])
            event = state.get("event", identity)
            self.assertEqual(event["revision"], 3)
            self.assertEqual(event["gameStatus"], "cancelled")
            self.assertEqual(len(state.all("event")), 4)
            self.assertEqual(state.get("event_revision", identity, 1)["timeConfidence"], "tbd")

    def test_unknown_and_verified_zero(self):
        summary = {**self.reference, "publishedCount": 42, "entries": None}
        self.publish(Retrieval("unpublished"), reference=summary)
        with self.store.transaction() as state:
            coverage, = state.all("catalog_coverage")
        self.assertEqual(coverage["publishedCount"], 42)
        self.assertIsNone(coverage["missingIds"])
        self.assertIsNone(coverage["matchCount"])
        zero = {**self.reference, "publishedCount": 0, "entries": []}
        self.assertEqual(self.publish(Retrieval("complete"), SECOND, zero)["status"], "complete")
        with self.store.transaction() as state:
            coverage, = state.all("catalog_coverage")
        self.assertEqual(coverage["publicationState"], "verified_empty")
        self.assertEqual(coverage["publishedCount"], 0)
        self.assertEqual(coverage["missingIds"], [])

    def test_independent_missing_game_blocks_nominally_complete_batch(self):
        self.publish(self.batch, reference=self.reference)
        receipt = self.publish(replace(self.batch, events=self.batch.events[:3]), SECOND, self.reference)
        self.assertEqual(receipt["status"], "partial")
        self.assertEqual(receipt["lastGoodAt"], FIRST)
        self.assertEqual(receipt["reconciliation"]["missingIds"], ["synthetic-enumerated-4"])
        with self.store.transaction() as state:
            self.assertEqual(len(state.all("event")), 4)
            coverage, = state.all("catalog_coverage")
            self.assertEqual(coverage["latestAttemptState"], "partial")
            self.assertEqual(coverage["missingIds"], [])

    def test_invalid_event_or_venue_rolls_back_partition_and_notices(self):
        broken_venue = {**self.batch.venues[1], "point": {"latitude": 91, "longitude": 0}}
        bad = replace(self.batch, venues=(self.batch.venues[0], broken_venue))
        receipt = self.publish(bad, reference=self.reference)
        self.assertEqual((receipt["status"], receipt["revisionCount"], receipt["lastGoodAt"]), ("invalid", 0, None))
        with self.store.transaction() as state:
            self.assertEqual(state.all("event"), [])
            self.assertEqual(state.all("venue"), [])
            self.assertEqual(state.all("catalog_notice"), [])

    def test_expired_lease_fences_late_writer_after_restart(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "ingestion.sqlite"
            store = SQLiteStore(path)
            one = CanonicalPublisher(store)
            self.assertEqual(one.acquire(self.fixture, SCOPE, now=FIRST, lease_id="old", due_only=True), "acquired")
            store.close()
            store = SQLiteStore(path)
            try:
                two = CanonicalPublisher(store)
                self.assertEqual(two.acquire(self.fixture, SCOPE, now=SECOND, lease_id="new", due_only=True), "acquired")
                old = two.publish(self.fixture, SCOPE, self.batch, retrieved_at=SECOND, lease_id="old")
                new = two.publish(self.fixture, SCOPE, self.batch, retrieved_at=SECOND, lease_id="new")
                self.assertEqual((old["status"], new["insertCount"]), ("superseded", 4))
                self.assertEqual(two.acquire(self.fixture, SCOPE, now=SECOND, lease_id="next", due_only=True), "not_due")
            finally:
                store.close()


class PartitionTest(TestCase):
    def test_365_day_span_crosses_leap_day_and_keeps_half_open_boundaries(self):
        start = date(2028, 2, 28)
        until = start + timedelta(days=365)
        chunks = list(partitions("synthetic", "2028", "regular", start, until))
        self.assertEqual(sum((p.until - p.start).days for p in chunks), 365)
        self.assertEqual(chunks[0].start, start)
        self.assertEqual(chunks[-1].until, until)
        self.assertTrue(all(a.until == b.start for a, b in zip(chunks, chunks[1:])))

    def test_subdivides_cap_and_rejects_persistent_cap_or_repeated_cursor(self):
        class Capped:
            source_id = "synthetic:cap"
            asset_version = "1"
            rights_reference = "synthetic"

            def fetch_events(self, scope, cursor):
                if (scope.until - scope.start).days > 1:
                    return SourcePage((), status="capped")
                return SourcePage(({"date": scope.start.isoformat()},))

        class Persistent(Capped):
            def fetch_events(self, scope, cursor):
                return SourcePage((), status="capped")

        class Loop(Capped):
            def fetch_events(self, scope, cursor):
                return SourcePage((), cursor="repeated")

        self.assertEqual(len(retrieve(Capped(), SCOPE).events), 4)
        self.assertEqual(retrieve(Persistent(), SCOPE).status, "partial")
        self.assertEqual(retrieve(Loop(), SCOPE).warnings, ("repeated cursor",))
