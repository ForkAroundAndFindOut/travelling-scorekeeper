from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.ingestion.schedules.replay_rad import replay
from backend.ingestion.schedules.storage import SQLiteStore, encode


class CapturedReplayTest(TestCase):
    def test_replay_two_synthetic_sports_and_reject_modified_capture(self):
        clock = "2026-12-04T06:17:00Z"
        start = date(2026, 12, 4)
        until = date(2026, 12, 7)
        common = {"id": 1, "season": 2026, "seasonType": "regular", "neutralSite": False,
                  "status": "scheduled", "startDate": "2026-12-05T20:00:00Z"}
        football = {
            **common, "week": 14, "awayTeam": {"classification": "fbs", "id": 1, "name": "Synthetic Away"},
            "homeTeam": {"classification": "fbs", "id": 2, "name": "Synthetic Home"},
            "startTimeTBD": False, "venue": {"id": 99, "name": "Synthetic Football Venue"},
            "statusCheckedAt": "2026-12-04T06:15:00Z",
        }
        basketball = {**common, "season": 2027, "startTimeTbd": False, "awayTeamId": 3, "homeTeamId": 4,
                      "awayTeam": "Synthetic Visiting Team", "homeTeam": "Synthetic Host Team",
                      "venueId": 9, "venue": "Synthetic Arena", "city": "Durham", "state": "NC"}
        records = {
            "cfbd-current": ("https://api.collegefootballdata.com/games/schedule?classification=fbs", {
                "games": [football], "selection": "active", "filters": {"classification": "fbs"},
                "window": {"year": 2026, "week": 14, "seasonType": "regular",
                           "startDate": "2026-11-30T08:00:00Z", "endDate": "2026-12-07T08:00:00Z"},
            }),
            "cfbd-venues": ("https://api.collegefootballdata.com/venues", [{"id": 99, "name": football["venue"]["name"]}]),
            "cbbd-cohort": (
                "https://api.collegebasketballdata.com/games?season=2027"
                "&startDateRange=2026-12-04T00:00:00Z&endDateRange=2026-12-20T23:59:59Z", [basketball],
            ),
            "cbbd-venues": ("https://api.collegebasketballdata.com/venues", [{"id": 9, "name": basketball["venue"]}]),
        }
        evidence = {
            "venues": [{
                "provider": "cbbd", "sourceVenueId": 9, "providerName": "Synthetic Arena",
                "knownBy": clock, "identityReference": "https://example.invalid/synthetic-identity",
                "pointReference": "https://example.invalid/synthetic-point", "point": {"latitude": 36, "longitude": -78},
                "city": "Durham", "region": "NC", "country": "US", "timeZone": "America/New_York",
            }],
            "stops": [{
                "provider": "cbbd", "sourceEventId": 1, "sourceVenueId": 9, "startUtc": common["startDate"],
                "reference": "https://example.invalid/synthetic-game", "knownBy": clock,
            }],
        }
        with TemporaryDirectory() as folder:
            path = Path(folder)
            receipts = []
            for name, (query, record) in records.items():
                raw = encode(record).encode()
                (path / (name + ".json")).write_bytes(raw)
                receipts.append({"name": name, "query": query, "http": 200, "count": 1,
                                 "retrievedAt": clock, "sha256": sha256(raw).hexdigest(), "bytes": len(raw)})
            (path / "receipts.json").write_text(encode(receipts), encoding="utf-8")
            store = SQLiteStore(":memory:")
            try:
                summary = replay(store, path, start=start, until=until, as_of=clock, evidence=evidence)
                self.assertEqual([r["insertCount"] for r in summary["scopedImports"]], [1, 1])
                self.assertEqual([r["independentStopMatches"] for r in summary["scopedImports"]], [0, 1])
                with store.transaction() as db:
                    self.assertTrue(all(r["publishedCount"] is None for r in db.all("catalog_coverage")))
                (path / "cbbd-cohort.json").write_text("[]", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Capture hash or byte count"):
                    replay(store, path, start=start, until=until, as_of=clock, evidence=evidence)
            finally:
                store.close()
