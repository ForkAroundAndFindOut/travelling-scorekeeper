"""Read the CC BY 4.0 schedules release from an operator-pinned byte stream."""

import csv
from datetime import date, datetime, time
from hashlib import sha256
from io import StringIO
from zoneinfo import ZoneInfo

from .partition import SourcePage, in_partition, instant, stamp


RELEASE_URL = "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv"
ATTRIBUTION = "NFLverse and Lee Sharpe, CC BY 4.0. Schedule fields selected and normalized."
_REQUIRED_FIELDS = {
    "game_id", "season", "game_type", "week", "gameday", "gametime", "away_team",
    "home_team", "away_score", "home_score", "location", "stadium_id", "stadium",
}
_POSTSEASON = {"WC", "DIV", "CON", "SB"}


def _known(value):
    return value if value and value not in {"NA", "NULL"} else None


class NFLverseRelease:
    source_id = "nflverse:schedules-release"
    rights_reference = "https://github.com/nflverse#licensing"
    retention_reference = "https://creativecommons.org/licenses/by/4.0/"

    def __init__(self, body, *, expected_sha256, source_updated_at, venue_inventory=None):
        self.asset_version = sha256(body).hexdigest()
        if self.asset_version != expected_sha256.lower():
            raise ValueError("NFLverse release digest mismatch")
        self.source_updated_at = stamp(instant(source_updated_at))
        self.venue_inventory = venue_inventory or {}
        reader = csv.DictReader(StringIO(body.decode("utf-8-sig"), newline=""))
        if not _REQUIRED_FIELDS <= set(reader.fieldnames or ()):
            raise ValueError("NFLverse schedules release columns changed")
        self.rows = {}
        for row in reader:
            if None in row or not all(row.get(key) is not None for key in _REQUIRED_FIELDS):
                raise ValueError("Malformed NFLverse schedule row")
            competition_phase = self._phase(row["game_type"])
            identity = row["season"], competition_phase
            self.rows.setdefault(identity, []).append(row)

    @staticmethod
    def _phase(raw_phase):
        if raw_phase == "REG":
            return "regular"
        if raw_phase in _POSTSEASON:
            return "postseason"
        raise ValueError(f"Unvalidated NFLverse schedule phase {raw_phase!r}")

    def fetch_events(self, scope, cursor):
        if cursor is not None or scope.competition != "nfl":
            raise ValueError("Unexpected NFLverse scope or cursor")
        rows = self.rows.get((scope.season, scope.phase))
        if not rows:
            return SourcePage((), status="partial", warnings=("Phase coverage unavailable in release",))
        records = [event for row in rows if in_partition(event := self._normalize(row, scope), scope)]
        return SourcePage(tuple(records), expected_count=len(records), source_updated_at=self.source_updated_at)

    def _normalize(self, row, scope):
        stadium_id = _known(row["stadium_id"])
        stadium = _known(row["stadium"])
        venue = None
        if stadium and stadium_id:
            verification = self.venue_inventory.get(stadium_id)
            venue = {"externalId": stadium_id, "name": stadium,
                     "evidence": self.rights_reference, **(verification or {})}
        source_date = date.fromisoformat(row["gameday"])
        kickoff = _known(row["gametime"])
        eastern = ZoneInfo("America/New_York")
        start = datetime.combine(source_date, time.fromisoformat(kickoff), eastern) if kickoff else None
        zone = venue.get("timeZone") if venue else None
        local_date = start.astimezone(ZoneInfo(zone)).date() if start and zone else None
        known_final = _known(row["home_score"]) is not None and _known(row["away_score"]) is not None
        location = row["location"].casefold()
        home, away = row["home_team"], row["away_team"]
        return {
            "sourceEventId": row["game_id"], "sourceUpdatedAt": self.source_updated_at,
            "sourceLocalDate": source_date.isoformat(),
            "sportId": "football", "leagueId": "nfl", "competitionIds": ["nfl"],
            "seasonId": scope.season, "phase": scope.phase, "round": row["week"], "eventKind": "game",
            "name": f"{away} at {home}" if location == "home" else f"{away} vs {home}",
            "participants": [{"teamId": f"nfl:{home}", "role": "home"},
                             {"teamId": f"nfl:{away}", "role": "away"}],
            "venue": venue, "localDate": local_date.isoformat() if local_date else None,
            "startUtc": stamp(start) if start else None, "endUtc": None,
            "timeConfidence": "confirmed" if start and known_final else "tentative" if start else "tbd",
            "gameStatus": "completed" if known_final else "scheduled", "conditional": False,
            "neutralSite": {"home": False, "neutral": True}.get(location),
        }
