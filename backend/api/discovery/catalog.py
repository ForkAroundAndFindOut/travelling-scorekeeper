"""Deterministic, network-free W2 stand-in for discovery verification."""

from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import dataclass
from hashlib import sha256
from math import asin, cos, radians, sin, sqrt
from typing import Literal, Protocol

from .models import (
    CompetitionCoverage, DataHealth, DiscoveryEvent, DiscoveryPage, Event, LocatedVenue,
    Point, RoadCoverage, SearchFilters, Venue, VenueDetail,
)

BBox = tuple[float, float, float, float]
PageBy = Literal["events", "venues"]


class InvalidCursor(ValueError):
    pass


class CatalogReader(Protocol):
    def search(self, filters: SearchFilters, bbox: BBox | None, origin: Point | None,
               cursor: str | None, limit: int, page_by: PageBy) -> DiscoveryPage: ...
    def get_venue(self, venue_id: str, filters: SearchFilters) -> VenueDetail | None: ...
    def get_event(self, event_id: str) -> DiscoveryEvent | None: ...
    def data_health(self) -> DataHealth: ...


def in_bbox(point: Point, bbox: BBox | None) -> bool:
    if bbox is None:
        return True
    west, south, east, north = bbox
    if not south <= point.latitude <= north:
        return False
    if west <= east:
        return west <= point.longitude <= east
    return point.longitude >= west or point.longitude <= east


def distance_meters(origin: Point | None, point: Point | None) -> float | None:
    if origin is None or point is None:
        return None
    first, second = radians(origin.latitude), radians(point.latitude)
    d_lat = (second - first) / 2
    d_lon = radians(point.longitude - origin.longitude) / 2
    chord = sin(d_lat) ** 2 + cos(first) * cos(second) * sin(d_lon) ** 2
    return 12_742_017.6 * asin(sqrt(min(1, max(0, chord))))


def matches(event: Event, filters: SearchFilters, league_ids: tuple[str, ...]) -> bool:
    if filters.sportId is not None and event.sportId != filters.sportId:
        return False
    if league_ids and not set(league_ids).intersection((event.leagueId, *event.competitionIds)):
        return False
    if filters.teamId is not None and filters.teamId not in event.teamIds:
        return False
    if event.startUtc is not None:
        return (
            (filters.fromUtc is None or filters.fromUtc <= event.startUtc)
            and (filters.untilUtc is None or event.startUtc < filters.untilUtc)
        )
    return (
        event.localDate is not None
        and filters.localDateFrom is not None
        and filters.localDateFrom <= event.localDate <= filters.localDateThrough
    )


@dataclass(frozen=True)
class FixtureCatalog:
    version: str
    events: tuple[Event, ...]
    venues: dict[str, Venue]
    coverage: tuple[CompetitionCoverage, ...]
    roads: RoadCoverage

    def get_venue(self, venue_id: str, filters: SearchFilters) -> VenueDetail | None:
        venue = self.venues.get(venue_id)
        if venue is None:
            return None
        league_ids = filters.selected_league_ids
        return VenueDetail(venue=venue, events=[
            event for event in self.events if event.venueId == venue_id and matches(event, filters, league_ids)
        ])

    def get_event(self, event_id: str) -> DiscoveryEvent | None:
        for event in self.events:
            if event.id == event_id:
                return self._row(event)
        return None

    def _row(self, event: Event, distance: float | None = None) -> DiscoveryEvent:
        venue = self.venues.get(event.venueId) if event.venueId is not None else None
        return DiscoveryEvent(event=event, venue=venue, distanceMeters=round(distance) if distance is not None else None)

    def data_health(self) -> DataHealth:
        rows = [self._row(event) for event in self.events]
        return DataHealth(
            catalogVersion=self.version,
            coverage=list(self.coverage),
            roadCoverage=self.roads,
            unknownDateEvents=[row for row in rows if row.event.localDate is None and row.event.startUtc is None],
            unresolvedEvents=[row for row in rows if row.venue is None or row.venue.point is None],
        )

    def search(self, filters: SearchFilters, bbox: BBox | None, origin: Point | None,
               cursor: str | None, limit: int, page_by: PageBy) -> DiscoveryPage:
        league_ids = filters.selected_league_ids
        # Preserve cursors for existing requests while binding multi-league cursors to the effective set.
        cursor_filters = filters.model_copy(update={"leagueId": league_ids[0] if len(league_ids) == 1 else None})
        cursor_query = (self.version, cursor_filters, bbox, origin, limit, page_by)
        if len(league_ids) > 1:
            cursor_query += (league_ids,)
        if filters.radiusMiles is not None or not filters.includeUnlocated:
            cursor_query += (filters.radiusMiles, filters.includeUnlocated)
        cursor_key = sha256(repr(cursor_query).encode()).hexdigest()[:24]
        offset = 0
        if cursor is not None:
            try:
                key, raw_offset = urlsafe_b64decode(cursor.encode()).decode().split(":")
                offset = int(raw_offset)
                if key != cursor_key or offset < limit or offset % limit:
                    raise ValueError
            except (ValueError, OverflowError):
                raise InvalidCursor("The cursor does not belong to this query.") from None

        located: list[tuple[float, str, DiscoveryEvent]] = []
        venue_events: dict[str, list[str]] = {}
        venue_distances: dict[str, float | None] = {}
        unlocated: list[DiscoveryEvent] = []

        for event in self.events:
            if not matches(event, filters, league_ids):
                continue
            venue = self.venues.get(event.venueId) if event.venueId is not None else None
            if venue is None or venue.point is None:
                if filters.includeUnlocated:
                    unlocated.append(self._row(event))
                continue
            if not in_bbox(venue.point, bbox):
                continue
            if venue.id not in venue_distances:
                venue_distances[venue.id] = distance_meters(origin, venue.point)
            distance = venue_distances[venue.id]
            if filters.radiusMiles is not None and (distance is None or distance > filters.radiusMiles * 1609.344):
                continue
            located.append((distance if distance is not None else 0, event.id, self._row(event, distance)))
            venue_events.setdefault(venue.id, []).append(event.id)

        located.sort(key=lambda item: item[:2])
        unlocated.sort(key=lambda row: row.event.id)
        venue_ids = sorted(venue_events, key=lambda venue_id: (venue_distances[venue_id] or 0, venue_id))
        map_venues = [
            LocatedVenue(
                venue=self.venues[venue_id],
                distanceMeters=round(venue_distances[venue_id]) if venue_distances[venue_id] is not None else None,
                eventCount=len(venue_events[venue_id]),
                eventIds=sorted(venue_events[venue_id]),
            )
            for venue_id in venue_ids
        ]
        stop = offset + limit
        total = len(located) if page_by == "events" else len(map_venues)
        if offset and offset >= max(total, len(unlocated)):
            raise InvalidCursor("The cursor is past the last result.")
        has_more = max(total, len(unlocated)) > stop
        page_events = [row for _, _, row in located[offset:stop]] if page_by == "events" else []
        return DiscoveryPage(
            catalogVersion=self.version,
            totalEvents=len(located),
            totalVenues=len(map_venues),
            totalUnlocated=len(unlocated),
            mapVenues=map_venues,
            venues=map_venues[offset:stop] if page_by == "venues" else [],
            events=page_events,
            unlocated=unlocated[offset:stop],
            coverage=[coverage for coverage in self.coverage if not league_ids or coverage.leagueId in league_ids],
            roadCoverage=self.roads,
            nextCursor=urlsafe_b64encode(f"{cursor_key}:{stop}".encode()).decode() if has_more else None,
        )
