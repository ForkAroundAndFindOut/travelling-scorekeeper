from datetime import date
from hashlib import sha256
from unittest import TestCase

from backend.ingestion.schedules.nflverse import NFLverseRelease
from backend.ingestion.schedules.partition import Partition, retrieve


class NFLverseReleaseTest(TestCase):
    def test_digest_eastern_kickoff_and_missing_phase(self):
        body = (
            "game_id,season,game_type,week,gameday,gametime,away_team,away_score,home_team,home_score,location,stadium_id,stadium\n"
            "synthetic-nfl-1,2026,REG,12,2026-12-03,20:00,SYN,,SYX,,Neutral,London,Synthetic neutral stadium\n"
        ).encode()
        pin = sha256(body).hexdigest()
        with self.assertRaisesRegex(ValueError, "digest"):
            NFLverseRelease(body, expected_sha256="wrong", source_updated_at="2026-12-03T22:00:00Z")
        source = NFLverseRelease(
            body, expected_sha256=pin, source_updated_at="2026-12-03T22:00:00Z",
            venue_inventory={"London": {"timeZone": "Europe/London"}},
        )
        before = date(2026, 12, 4)
        after = date(2026, 12, 5)
        event, = retrieve(source, Partition("nfl", "2026", "regular", before, after)).events
        self.assertEqual(event["startUtc"], "2026-12-04T01:00:00.000000Z")
        self.assertEqual(event["localDate"], "2026-12-04")
        self.assertEqual(event["sourceLocalDate"], "2026-12-03")
        self.assertEqual(event["timeConfidence"], "tentative")
        self.assertTrue(event["neutralSite"])
        self.assertEqual(retrieve(source, Partition("nfl", "2026", "preseason", before, after)).status, "partial")
