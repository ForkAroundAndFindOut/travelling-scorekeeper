from datetime import date
from unittest import TestCase

from backend.ingestion.schedules.partition import Partition, retrieve
from backend.ingestion.schedules.rad import CBBDGames, CFBDGames


class RadFixturesTest(TestCase):
    def test_cfbd_bulk_fbs_fcs_cross_membership_and_scope_guard(self):
        row = {
            "id": 101, "season": 2026, "week": 14, "seasonType": "regular",
            "startDate": "2026-12-05T20:00:00Z", "startTimeTBD": True, "completed": False,
            "homeId": 300, "homeTeam": "Synthetic FBS", "homeClassification": "fbs",
            "awayId": 301, "awayTeam": "Synthetic FCS", "awayClassification": "fcs",
            "venueId": 100, "venue": "Synthetic stadium", "neutralSite": True,
        }
        outbound = []

        def request(path, query):
            outbound.append((path, query))
            return [row]

        scope = Partition("ncaa-fbs", "2026", "regular", date(2026, 12, 3), date(2026, 12, 7))
        adapter = CFBDGames(request)
        event, = retrieve(adapter, scope).events
        self.assertEqual(event["competitionIds"], ["ncaa-fbs", "ncaa-fcs"])
        self.assertIsNone(event["startUtc"])
        self.assertEqual(event["timeConfidence"], "tbd")
        self.assertEqual(event["gameStatus"], "unknown")
        self.assertEqual(event["venue"]["externalId"], "100")
        self.assertEqual(retrieve(adapter, scope).events, (event,))
        self.assertEqual(outbound, [("/games", {"year": 2026, "seasonType": "regular", "classification": "fbs"})])
        row["homeClassification"] = "iii"
        with self.assertRaisesRegex(ValueError, "requested subdivision"):
            retrieve(CFBDGames(request), scope)

    def test_cfbd_week_uses_explicit_calendar_query_shape_and_checked_status(self):
        row = {
            "id": 102, "season": 2026, "week": 15, "seasonType": "regular",
            "startDate": "2026-12-05T20:00:00Z", "startTimeTBD": False,
            "status": "scheduled", "neutralSite": False,
            "homeTeam": {"id": 300, "name": "Synthetic FBS", "classification": "fbs"},
            "awayTeam": {"id": None, "name": "Synthetic bracket slot", "classification": None},
            "venue": None,
        }
        scope = Partition("ncaa-fbs", "2026", "regular", date(2026, 12, 3), date(2026, 12, 7))

        def request(path, query):
            self.assertEqual(path, "/games/schedule")
            self.assertEqual(query, {"year": 2026, "seasonType": "regular", "classification": "fbs", "week": 15})
            return {"selection": "explicit", "filters": {"classification": "fbs"}, "games": [row]}

        event, = CFBDGames(request).evaluate_week(scope, week=15).events
        self.assertEqual(event["gameStatus"], "scheduled")
        self.assertEqual(event["participants"][1]["slotLabel"], "Synthetic bracket slot")
        self.assertIsNone(event["venue"])

    def test_cbbd_inclusive_provider_boundary_window_and_explicit_cancel(self):
        row = {
            "id": 202, "season": 2027, "seasonType": "regular", "startDate": "2026-12-04T19:00:00Z",
            "startTimeTbd": False, "neutralSite": True, "status": "cancelled", "venueId": 106,
            "venue": "Synthetic foreign arena", "city": "London", "state": None,
            "homeTeamId": 403, "homeTeam": "Synthetic Home", "awayTeamId": 404, "awayTeam": "Synthetic Away",
        }
        boundary = {**row, "id": 203, "startDate": "2026-12-07T00:00:00Z", "status": "scheduled"}
        scope = Partition("ncaa-mbb", "2027", "regular", date(2026, 12, 3), date(2026, 12, 7))

        def request(path, params):
            self.assertEqual(path, "/games")
            self.assertEqual(params["season"], 2027)
            self.assertEqual(params["startDateRange"], "2026-12-03T00:00:00.000000Z")
            self.assertEqual(params["endDateRange"], "2026-12-07T00:00:00.000000Z")
            return [row, boundary]

        result = retrieve(CBBDGames(request, verified_venues={"106": {"timeZone": "Europe/London"}}), scope)
        event, = result.events
        self.assertEqual(event["gameStatus"], "cancelled")
        self.assertIn("collegebasketballdata.com", event["statusEvidence"])
        self.assertEqual(event["localDate"], "2026-12-04")
        self.assertEqual(retrieve(CBBDGames(lambda *_: [row], cap=1), scope).status, "partial")
