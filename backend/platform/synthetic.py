"""Offline demonstration of the Dec. 4–6, 2026 weekend from Raleigh.

All venues, games, source evidence, and road quantities are synthetic. The
fixture reuses geographic example points from the W0 v1 contract pack.
"""

from datetime import date

from backend.ingestion.schedules.partition import Partition, Retrieval, instant
from backend.ingestion.schedules.publication import CanonicalPublisher
from backend.routing.matrix.models import Coverage, Point, Snap
from backend.routing.matrix.service import TravelEstimator
from backend.routing.providers.osrm import ProviderFailure
from contracts.v1.fixtures import CORRIDORS, NETWORK, RALEIGH

CLOCK = "2026-12-03T20:00:00Z"
AVAILABILITY = {"fromUtc": "2026-12-04T13:00:00Z", "untilUtc": "2026-12-07T03:00:00Z"}
NETWORK_VERSION = NETWORK
EASTERN_TIME = "America/New_York"
OUTSIDE_POINT = {"latitude": 51.51, "longitude": -0.13}
TERMINAL_START = "2026-12-05T23:00:00Z"
REGIONAL_BBOX = (-81.25, 33.5, -76.5, 38.3)
_WEST, _SOUTH, _EAST, _NORTH = REGIONAL_BBOX
COVERAGE = Coverage(((_WEST, _SOUTH), (_EAST, _SOUTH), (_EAST, _NORTH), (_WEST, _NORTH), (_WEST, _SOUTH)))
ROAD_SOURCE = "synthetic:regional-road"
ROAD_DESCRIPTION = "Synthetic road graph for Raleigh and the west, north and south fixture venues."

_SEASON = "2026-27"
_SOURCE_UPDATED_AT = "2026-12-03T19:00:00Z"
_REFERENCE_VERIFIED_AT = "2026-12-03T19:30:00Z"
_REFERENCE_IDS = {
    "basketball": ("basketball-west", "basketball-north", "basketball-south",
                   "basketball-unlocated", "basketball-outside"),
    "football": ("football-raleigh",),
}


class _ScheduleFixture:
    source_id = "synthetic:weekend-schedules"
    asset_version = "synthetic-weekend-schedules-v1"
    rights_reference = "Synthetic fixture schedule"
    retention_reference = "synthetic:project-owned-test-vectors"


def _venue(identifier, name, city, point, *, country="US", zone=EASTERN_TIME):
    return {
        "externalId": identifier, "name": name, "city": city, "country": country,
        "point": point, "timeZone": zone, "evidence": "Synthetic fixture venue",
        "sourceUpdatedAt": _SOURCE_UPDATED_AT,
    }


def _game(sport, place, name, day, *, start=None, end=None, venue_id=None):
    league = f"synthetic-{sport}"
    return {
        "sourceEventId": f"{sport}-{place}", "sportId": sport, "leagueId": league,
        "competitionIds": [league], "seasonId": _SEASON, "phase": "regular",
        "eventKind": "game", "name": name, "sourceVenueId": venue_id,
        "participants": [{"role": "home", "teamId": f"synthetic-{place}"},
                         {"role": "away", "teamId": "synthetic-visitors"}],
        "localDate": day, "startUtc": start, "endUtc": end,
        "timeConfidence": "confirmed" if start else "tbd", "gameStatus": "scheduled",
        "conditional": False, "neutralSite": False, "sourceUpdatedAt": _SOURCE_UPDATED_AT,
    }


def seed(publisher: CanonicalPublisher) -> tuple[dict, ...]:
    """Publish the fixed slate once, with stable canonical IDs and source timestamps."""
    venues = (
        _venue("west", "Synthetic West Arena", "Triad, NC", CORRIDORS["west"][0]),
        _venue("north", "Synthetic North Arena", "Central Virginia", CORRIDORS["north"][0]),
        _venue("south", "Synthetic South Arena", "Cape Fear, NC", CORRIDORS["south"][0]),
        _venue("outside", "Synthetic London Arena", "London", OUTSIDE_POINT, country="GB", zone="Europe/London"),
        _venue("raleigh", "Synthetic Raleigh Field", "Raleigh, NC", RALEIGH),
    )
    games = {
        "basketball": (
            *(_game("basketball", region, f"Synthetic {region.title()} Game", "2026-12-05",
                    start=TERMINAL_START, end="2026-12-06T01:00:00Z", venue_id=region)
              for region in CORRIDORS),
            _game("basketball", "unlocated", "Synthetic Unlocated Game", "2026-12-05"),
            _game("basketball", "outside", "Synthetic London Game", "2026-12-06",
                  start="2026-12-06T16:00:00Z", end="2026-12-06T18:00:00Z", venue_id="outside"),
        ),
        "football": (
            _game("football", "raleigh", "Synthetic Raleigh Football", "2026-12-05",
                  start="2026-12-05T16:00:00Z", end="2026-12-05T19:00:00Z", venue_id="raleigh"),
        ),
    }

    receipts = []
    for sport, events in games.items():
        scope = Partition(f"synthetic-{sport}", _SEASON, "regular", date(2026, 12, 4), date(2026, 12, 8))
        reference_ids = _REFERENCE_IDS[sport]
        reference = {
            "scope": scope.as_dict(), "sourceId": "synthetic:weekend-census", "publishedCount": len(reference_ids),
            "evidenceReference": f"synthetic:weekend-census/{sport}", "verifiedAt": _REFERENCE_VERIFIED_AT,
            "entries": [{"sourceEventId": identifier, "referenceId": f"synthetic:census:{identifier}"}
                        for identifier in reference_ids],
        }
        batch = Retrieval("complete", events, venues, _SOURCE_UPDATED_AT)
        receipt = publisher.publish(_ScheduleFixture(), scope, batch, retrieved_at=CLOCK, reference=reference)
        if receipt["status"] not in {"complete", "superseded"}:
            raise RuntimeError(f"Synthetic {sport} schedule publication failed ({receipt['status']})")
        receipts.append(receipt)
    return tuple(receipts)


def resolve_origin_zone(point: dict) -> str | None:
    """Resolve the named sample area in the fixture's geographic vocabulary."""
    location = Point(point["latitude"], point["longitude"], "fixture-origin")
    return EASTERN_TIME if COVERAGE.contains(location) else None


_POINTS = {
    (coords["longitude"], coords["latitude"]): name
    for name, coords in {"raleigh": RALEIGH, **{key: row[0] for key, row in CORRIDORS.items()}}.items()
}
_EDGES = {
    **{("raleigh", region): (seconds, meters) for region, (_, seconds, meters) in CORRIDORS.items()},
    ("west", "raleigh"): (7800, 159000),
    ("north", "raleigh"): (10600, 258000),
    ("south", "raleigh"): (8600, 201000),
    ("north", "west"): (14400, 318000),
}


class _RegionalGraph:
    source = ROAD_SOURCE
    profile = "driving"
    network_version = NETWORK_VERSION
    max_coordinates = 50

    @staticmethod
    def snap(point):
        coordinates = point.coordinates
        name = _POINTS.get(coordinates)
        if name is None:
            raise ProviderFailure("out_of_coverage", "SYNTHETIC_POINT_UNMAPPED")
        return Snap(coordinates, coordinates, name)

    @staticmethod
    def _quantities(source, destination):
        if source.hint == destination.hint:
            return 0, 0
        return _EDGES.get((source.hint, destination.hint), (None, None))

    def table(self, snaps, sources, destinations):
        starts = [snaps[index] for index in sources]
        ends = [snaps[index] for index in destinations]
        cells = [[self._quantities(start, end) for end in ends] for start in starts]
        return {
            "sources": [{"location": snap.coordinate} for snap in starts],
            "destinations": [{"location": snap.coordinate} for snap in ends],
            "durations": [[seconds for seconds, _ in row] for row in cells],
            "distances": [[meters for _, meters in row] for row in cells],
        }

    def route(self, source, destination):
        seconds, meters = self._quantities(source, destination)
        if seconds is None:
            raise ProviderFailure("no_route", "DISCONNECTED")
        coordinates = [source.coordinate, destination.coordinate]
        return {
            "routes": [{"duration": seconds, "distance": meters,
                        "geometry": {"type": "LineString", "coordinates": coordinates}}],
            "waypoints": [{"location": coordinate} for coordinate in coordinates],
        }


def make_estimator() -> TravelEstimator:
    """Use W4's matrix, cache, and geometry paths against the offline graph."""
    return TravelEstimator(_RegionalGraph(), COVERAGE, clock=lambda: instant(CLOCK))
