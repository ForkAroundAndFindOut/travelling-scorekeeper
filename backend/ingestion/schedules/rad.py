"""Explicitly constructed CFBD/CBBD evaluation adapters. No scheduled registration."""

from datetime import datetime, time, timezone
import json
import os
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

from .partition import SourcePage, in_partition, instant, stamp


CFBD_HOST = "https://api.collegefootballdata.com"
CBBD_HOST = "https://api.collegebasketballdata.com"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class EvaluationRequestError(OSError):
    def __init__(self, status, retry_after):
        super().__init__(f"Provider evaluation request returned HTTP {status}")
        self.status = status
        self.retry_after = retry_after


def evaluation_transport(sport, *, request_budget=12, timeout_seconds=15):
    """Read the documented key from the process environment. Return a bounded GET callable."""
    if sport not in {"football", "basketball"}:
        raise ValueError("Unsupported Rad Sports Analytics sport")
    host = CFBD_HOST if sport == "football" else CBBD_HOST
    primary, secondary = ("CFBD_API_KEY", "CBBD_API_KEY") if sport == "football" else ("CBBD_API_KEY", "CFBD_API_KEY")
    key = os.environ.get(primary) or os.environ.get(secondary)
    if not key:
        raise ValueError(f"Configure {primary} or the shared {secondary} in the process environment")
    routes = {"/info", "/info/usage", "/games", "/venues"}
    if sport == "football":
        routes.update({"/calendar", "/games/schedule"})
    opener = build_opener(_NoRedirect())
    remaining = request_budget

    def request(path, params):
        nonlocal remaining
        if path not in routes:
            raise ValueError("Unsupported provider evaluation endpoint")
        if remaining <= 0:
            raise ValueError("Provider evaluation request budget exhausted")
        remaining -= 1
        suffix = f"?{urlencode(params)}" if params else ""
        query = Request(f"{host}{path}{suffix}", headers={
            "Authorization": f"Bearer {key}", "Accept": "application/json",
        })
        try:
            with opener.open(query, timeout=timeout_seconds) as response:
                if response.headers.get_content_type() != "application/json":
                    raise ValueError("Provider did not return JSON")
                body = response.read(16 * 1024 * 1024 + 1)
                if len(body) > 16 * 1024 * 1024:
                    raise ValueError("Provider response exceeds evaluation byte limit")
                return json.loads(body)
        except HTTPError as error:
            raise EvaluationRequestError(error.code, error.headers.get("Retry-After")) from None

    return request


def _provider_id(value):
    return str(int(value)) if type(value) in (int, float) and value > 0 and int(value) == value else None


def _participant(provider, role, team_id, name):
    team = _provider_id(team_id)
    return {"role": role, "teamId": f"{provider}:{team}" if team else None,
            "slotLabel": None if team else name or "TBD"}


def _event(source, scope, row, home, away, venue, status, time_tbd, *, round_name=None, conditional=False):
    identity = _provider_id(row["id"])
    if not identity or str(row["season"]) != scope.season or row["seasonType"] != scope.phase:
        raise ValueError("Provider game identity, season or phase disagrees with the query")
    raw = row["startDate"]
    provided = instant(raw) if raw is not None else None
    start = provided if time_tbd is False else None
    zone = (venue or {}).get("timeZone")
    event_date = start.astimezone(ZoneInfo(zone)).date().isoformat() if start and zone else None
    if isinstance(venue, dict) and not venue.get("name"):
        venue = None
    return {
        "sourceEventId": identity, "sportId": source.sport_id, "leagueId": source.league_id,
        "seasonId": scope.season, "competitionIds": [scope.competition], "phase": scope.phase,
        "eventKind": "game", "name": f"{away[1] or 'TBD'} vs {home[1] or 'TBD'}",
        "participants": [_participant(source.source_id, "home", *home),
                         _participant(source.source_id, "away", *away)],
        "round": round_name, "localDate": event_date,
        "sourceLocalDate": provided.date().isoformat() if provided else None,
        "startUtc": stamp(start) if start else None, "timeConfidence": "confirmed" if start else "tbd",
        "gameStatus": status, "conditional": conditional, "neutralSite": row["neutralSite"],
        "venue": venue,
    }


def _venue(name, external_id, city, region, evidence, inventory):
    return {
        "externalId": external_id, "name": name, "city": city, "region": region, "evidence": evidence,
        **inventory.get(external_id, {}),
    } if external_id else None


class CFBDGames:
    source_id = "cfbd"
    sport_id = "football"
    league_id = "ncaa-football"
    asset_version = "cfbd-games-calendar-schedule-doc-2026-12-03"
    rights_reference = "https://collegefootballdata.com/terms"
    retention_reference = rights_reference + "#12-enforcement-and-termination"

    def __init__(self, request, *, verified_venues=None):
        self.request = request
        self.inventory = verified_venues or {}
        self._seasons = {}

    @staticmethod
    def _query(scope):
        classification = {"ncaa-fbs": "fbs", "ncaa-fcs": "fcs"}.get(scope.competition)
        if classification is None or scope.phase not in {"regular", "postseason"}:
            raise ValueError("Unsupported CFBD competition or phase")
        return {"year": int(scope.season), "seasonType": scope.phase, "classification": classification}

    def fetch_events(self, scope, cursor):
        if cursor is not None:
            raise ValueError("CFBD /games has no documented cursor")
        params = self._query(scope)
        key = (scope.competition, scope.season, scope.phase)
        if key not in self._seasons:
            self._seasons[key] = self._normalize_set(scope, self.request("/games", params), params["classification"])
        return self._page(self._seasons[key], scope)

    def calendar(self, year):
        return self.request("/calendar", {"year": int(year)})

    def evaluate_week(self, scope, *, week):
        params = self._query(scope)
        result = self.request("/games/schedule", {**params, "week": int(week)})
        if result.get("selection") != "explicit" or result["filters"]["classification"] != params["classification"]:
            return SourcePage((), status="partial", warnings=("CFBD returned an unexpected schedule selection",))
        games = result["games"]
        if any(row.get("week") != week for row in games):
            return SourcePage((), status="partial", warnings=("CFBD returned an unexpected schedule week",))
        return self._page(self._normalize_set(scope, games, params["classification"], weekly=True), scope)

    def _normalize_set(self, scope, rows, classification, *, weekly=False):
        if not isinstance(rows, list):
            raise ValueError("Unexpected CFBD games payload")
        normalized = []
        for source in rows:
            home = source["homeTeam"] if weekly else {
                "id": source["homeId"], "name": source["homeTeam"], "classification": source["homeClassification"],
            }
            away = source["awayTeam"] if weekly else {
                "id": source["awayId"], "name": source["awayTeam"], "classification": source["awayClassification"],
            }
            classifications = {home["classification"], away["classification"]}
            if classification not in classifications:
                raise ValueError("CFBD response does not match the requested subdivision")
            detail = (source["venue"] or {}) if weekly else {"id": source["venueId"], "name": source["venue"]}
            venue = _venue(detail.get("name"), _provider_id(detail.get("id")), detail.get("city"),
                           detail.get("state"), CFBD_HOST + "/api/venues", self.inventory)
            status = source["status"] if weekly else "completed" if source["completed"] else "unknown"
            playoff = source.get("playoff") or {}
            game = _event(
                self, scope, source, (home["id"], home["name"]), (away["id"], away["name"]),
                venue, status, source["startTimeTBD"], round_name=playoff.get("roundName") or str(source["week"]),
            )
            game["competitionIds"] = sorted(f"ncaa-{item}" for item in classifications if item in {"fbs", "fcs"})
            normalized.append(game)
        return tuple(normalized)

    @staticmethod
    def _page(events, scope):
        matches = tuple(event for event in events if in_partition(event, scope))
        return SourcePage(matches, expected_count=len(matches))


class CBBDGames:
    source_id = "cbbd"
    sport_id = "basketball"
    league_id = "ncaa-mbb"
    asset_version = "cbbd-games-doc-2026-12-03"
    rights_reference = "https://collegebasketballdata.com/terms"
    retention_reference = rights_reference + "#12-enforcement-and-termination"

    def __init__(self, request, *, verified_venues=None, cap=3000):
        self.request = request
        self.inventory = verified_venues or {}
        self.cap = cap

    def fetch_events(self, scope, cursor):
        if cursor is not None or scope.competition != "ncaa-mbb" or scope.phase not in {"preseason", "regular", "postseason"}:
            raise ValueError("Unsupported CBBD scope or cursor")
        rows = self.request("/games", {
            "season": int(scope.season), "seasonType": scope.phase,
            "startDateRange": stamp(datetime.combine(scope.start, time.min, timezone.utc)),
            "endDateRange": stamp(datetime.combine(scope.until, time.min, timezone.utc)),
        })
        if not isinstance(rows, list):
            raise ValueError("Unexpected CBBD games payload")
        if len(rows) >= self.cap:
            return SourcePage((), status="capped", warnings=("CBBD games response reached its list cap",))
        normalized = []
        for row in rows:
            venue = _venue(row["venue"], _provider_id(row["venueId"]), row["city"], row["state"],
                           CBBD_HOST + "/api/venues", self.inventory)
            status = "completed" if row["status"] == "final" else row["status"]
            game = _event(self, scope, row, (row["homeTeamId"], row["homeTeam"]),
                          (row["awayTeamId"], row["awayTeam"]), venue, status, row["startTimeTbd"],
                          round_name=row.get("tournament"))
            if status == "cancelled":
                game["statusEvidence"] = CBBD_HOST + "/api/games"
            if in_partition(game, scope):
                normalized.append(game)
        return SourcePage(tuple(normalized), expected_count=len(normalized))
