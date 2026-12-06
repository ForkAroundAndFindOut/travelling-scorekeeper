"""W3 discovery read models. Adapt W2 catalog output at the composition boundary."""

from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class Point(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class SearchFilters(BaseModel):
    fromUtc: datetime | None = None
    untilUtc: datetime | None = None
    localDateFrom: date | None = None
    localDateThrough: date | None = None
    sportId: str | None = None
    leagueId: str | None = None
    teamId: str | None = None
    leagueIds: tuple[str, ...] = Field(default=(), repr=False)
    radiusMiles: float | None = Field(default=None, gt=0, allow_inf_nan=False, repr=False)
    includeUnlocated: bool = Field(default=True, repr=False)

    @property
    def selected_league_ids(self) -> tuple[str, ...]:
        identifiers = set(self.leagueIds)
        if self.leagueId is not None:
            identifiers.add(self.leagueId)
        return tuple(sorted(identifiers))

    @model_validator(mode="after")
    def validate_window(self):
        for bound in (self.fromUtc, self.untilUtc):
            if bound is not None and bound.utcoffset() != timedelta(0):
                raise ValueError("Exact availability must be expressed in UTC.")
        if (self.fromUtc is None) != (self.untilUtc is None):
            raise ValueError("Supply both exact availability bounds.")
        if self.fromUtc is not None and self.untilUtc is not None and self.fromUtc >= self.untilUtc:
            raise ValueError("Latest completion must follow earliest departure.")
        if (self.localDateFrom is None) != (self.localDateThrough is None):
            raise ValueError("Supply both local calendar dates.")
        if self.localDateFrom is not None and self.localDateFrom > self.localDateThrough:
            raise ValueError("The local date range is reversed.")
        return self


class Parking(BaseModel):
    status: Literal["free", "conditional_free", "credential_required", "paid", "unknown"]
    restrictions: str | None = None
    sourceUrl: str | None = None
    verifiedAt: datetime | None = None


class Venue(BaseModel):
    id: str
    name: str
    locality: str | None = None
    address: str | None = None
    point: Point | None = None
    entrance: Point | None = None
    timeZone: str | None = None
    coordinateVersion: int | None = None
    websiteUrl: str | None = None
    teamIds: tuple[str, ...] = ()
    parking: Parking | None = None
    attribution: str


class Event(BaseModel):
    id: str
    name: str
    sportId: str
    leagueId: str
    competitionIds: tuple[str, ...] = ()
    seasonId: str
    teamIds: tuple[str, ...]
    venueId: str | None
    locationLabel: str | None = None
    venueTimeZone: str | None
    localDate: date | None
    startUtc: datetime | None
    endUtc: datetime | None = None
    timeConfidence: Literal["confirmed", "tentative", "tbd"]
    status: Literal["scheduled", "in_progress", "completed", "postponed", "cancelled", "unknown"]
    neutral: bool | None = None
    conditional: bool = False
    planningAvailable: bool = True
    revision: int
    attribution: str


class CompetitionCoverage(BaseModel):
    leagueId: str
    seasonId: str
    phase: str
    fromDate: date
    throughDate: date
    asOf: datetime
    access: str
    publication: Literal["complete", "partial", "unpublished", "unknown"]
    freshness: Literal["current", "stale", "unknown"]
    publishedCount: int | None = Field(default=None, ge=0)
    matchedCount: int | None = Field(default=None, ge=0)
    missingCount: int | None = Field(default=None, ge=0)
    extraCount: int | None = Field(default=None, ge=0)
    venueIdCount: int | None = Field(default=None, ge=0)
    pointCount: int | None = Field(default=None, ge=0)
    confirmedStartCount: int | None = Field(default=None, ge=0)
    reference: str | None = None
    verifiedAt: datetime | None = None
    lastGoodAt: datetime | None = None
    verifiedEmptyImport: bool = False

    @model_validator(mode="after")
    def verify_denominator(self):
        if self.publishedCount is not None and not (self.reference and self.verifiedAt):
            raise ValueError("Published counts require independent evidence.")
        if self.publishedCount == 0 and not (
            self.verifiedEmptyImport and self.publication == "complete" and self.matchedCount == 0
        ):
            raise ValueError("A verified zero requires an independently verified complete empty import.")
        return self


class RoadCoverage(BaseModel):
    status: Literal["available", "unavailable", "unknown"]
    networkVersion: str | None = None
    description: str


class LocatedVenue(BaseModel):
    venue: Venue
    distanceMeters: int | None
    eventCount: int
    eventIds: list[str] = Field(default_factory=list)


class DiscoveryEvent(BaseModel):
    event: Event
    venue: Venue | None
    distanceMeters: int | None


class DiscoveryPage(BaseModel):
    catalogVersion: str
    totalEvents: int
    totalVenues: int
    totalUnlocated: int
    mapVenues: list[LocatedVenue]
    venues: list[LocatedVenue]
    events: list[DiscoveryEvent]
    unlocated: list[DiscoveryEvent]
    nextCursor: str | None
    coverage: list[CompetitionCoverage]
    roadCoverage: RoadCoverage


class VenueDetail(BaseModel):
    venue: Venue
    events: list[Event]


class DataHealth(BaseModel):
    catalogVersion: str
    coverage: list[CompetitionCoverage]
    roadCoverage: RoadCoverage
    unknownDateEvents: list[DiscoveryEvent]
    unresolvedEvents: list[DiscoveryEvent]
