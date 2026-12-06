from unittest import TestCase

from backend.ingestion.schedules.storage import SQLiteStore
from backend.venues.resolver import VenueResolver


class VenueResolutionTest(TestCase):
    def test_rename_distinct_adjacent_site_and_entrance_correction(self):
        store = SQLiteStore(":memory:")
        self.addCleanup(store.close)
        notices = []
        synthetic = {
            "externalId": "synthetic-arena", "name": "Synthetic Old Arena",
            "city": "Durham", "region": "NC", "country": "US",
            "address": "1 Synthetic Campus Road", "timeZone": "America/New_York",
            "point": {"latitude": 36.001, "longitude": -78.9},
            "evidence": "synthetic:venue-inventory",
        }
        with store.transaction(write=True) as state:
            resolver = VenueResolver(state, lambda name: name, notices.append)
            a = resolver.resolve_venue(synthetic, provider="fixture", at="2026-11-30T12:00:00Z")
            b = resolver.resolve_venue(
                {**synthetic, "name": "Synthetic New Arena"},
                provider="fixture", at="2026-12-01T12:00:00Z",
            )
            adjacent = resolver.resolve_venue(
                {**synthetic, "name": "Synthetic Fieldhouse", "externalId": "synthetic-fieldhouse",
                 "point": {"latitude": 36.002, "longitude": -78.9}},
                provider="fixture", at="2026-12-01T12:00:00Z",
            )
            c = resolver.resolve_venue(
                {**synthetic, "name": "Synthetic New Arena",
                 "entrance": {"latitude": 36.001, "longitude": -78.901}},
                provider="fixture", at="2026-12-02T12:00:00Z",
            )
            late = resolver.resolve_venue(synthetic, provider="fixture", at="2026-11-30T12:00:00Z")
            missing = resolver.resolve_venue({"name": "TBD"}, provider="fixture", at="2026-12-02T12:00:00Z")
        self.assertEqual(a["venueId"], b["venueId"])
        self.assertEqual(b["venueId"], c["venueId"])
        self.assertNotEqual(adjacent["venueId"], a["venueId"])
        self.assertEqual(c["venue"]["aliases"], ["Synthetic Old Arena"])
        self.assertEqual(c["venue"]["coordinateVersion"], 1)
        self.assertEqual(c["venue"]["entranceVersion"], 1)
        self.assertEqual(late["venue"], c["venue"])
        self.assertIsNone(missing["venueId"])
        self.assertEqual(len(notices), 2)
        self.assertIn("entranceVersion", notices[1]["changedFields"])
