from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from .common import Count, Id, Point, Revision, TimeWindow, TimeZone, UtcInstant, WireModel


class SourceRef(WireModel):
    provider: Id
    entity_type: Id
    external_id: Id


class Observation(WireModel):
    source_ref: SourceRef
    source_updated_at: UtcInstant | None
    rights_ref: Id
    fields: dict[str, object]


class SourceBatch(WireModel):
    source_id: Id
    asset_version: Id
    competition_id: Id
    season_id: Id
    phase: Id
    partition: TimeWindow
    partition_time_zone: TimeZone
    retrieved_at: UtcInstant
    source_updated_at: UtcInstant | None
    rights_ref: Id
    retention_ref: Id
    next_cursor: str | None
    coverage_state: Literal["complete", "partial", "capped", "failed"]
    complete: bool
    expected_count: Count | None
    received_count: Count
    warnings: list[str]
    observations: list[Observation]


class ImportReceipt(WireModel):
    source_id: Id
    asset_version: Id
    competition_id: Id
    season_id: Id
    phase: Id
    partition: TimeWindow
    partition_time_zone: TimeZone
    retrieved_at: UtcInstant
    source_updated_at: UtcInstant | None
    rights_ref: Id
    retention_ref: Id
    coverage_state: Literal["complete", "partial", "capped", "failed"]
    inserted: Count
    updated: Count
    duplicate: Count
    quarantined: Count
    revisions: Count
    last_good_at: UtcInstant | None


class Venue(WireModel):
    id: Id
    name: str
    locality: str | None
    address: str | None
    country: str | None
    point: Point | None
    routable_point: Point | None = None
    time_zone: TimeZone | None
    coordinate_version: Revision
    resolution: Literal["matched", "created", "ambiguous", "unresolved"]
    provenance: list[Id]


class Participant(WireModel):
    role: Id
    team_id: Id | None
    slot_label: str | None


class EventSession(WireModel):
    id: Id
    event_id: Id
    venue_id: Id | None
    local_date: date | None
    start_utc: UtcInstant | None
    end_utc: UtcInstant | None
    time_confidence: Literal["confirmed", "tentative", "tbd"]


class SportsEvent(WireModel):
    id: Id
    sport_id: Id
    league_id: Id
    competition_ids: list[Id]
    season_id: Id
    phase: Id
    round: str | None = None
    kind: Literal["game", "tournament"]
    name: str
    participants: list[Participant]
    venue_id: Id | None
    local_date: date | None
    start_utc: UtcInstant | None
    end_utc: UtcInstant | None
    venue_time_zone: TimeZone | None
    time_confidence: Literal["confirmed", "tentative", "tbd"]
    status: Literal["scheduled", "in_progress", "completed", "postponed", "cancelled", "unknown"]
    conditional: bool
    neutral: bool | None
    source_updated_at: UtcInstant | None
    verified_at: UtcInstant
    revision: Revision
    sessions: list[EventSession] = Field(default_factory=list)


class CatalogCoverage(WireModel):
    competition_id: Id
    season_id: Id
    phase: Id
    window: TimeWindow
    as_of: UtcInstant
    source_access: Literal["available", "unavailable", "pending"]
    published_count: Count | None
    reference: str | None
    reference_verified_at: UtcInstant | None
    matched_ids: list[Id] | None
    missing_ids: list[Id] | None
    extra_ids: list[Id] | None
    venue_id_count: Count | None
    venue_point_count: Count | None
    confirmed_start_count: Count | None
    complete: bool
    fresh: bool
    last_good_at: UtcInstant | None

    @model_validator(mode="after")
    def check_verified_count(self):
        if self.published_count is not None and (not self.reference or self.reference_verified_at is None):
            raise ValueError("published counts require an independent reference and verification timestamp")
        if self.published_count == 0 and not (
            self.complete and self.matched_ids == [] and self.missing_ids == [] and self.extra_ids == []
        ):
            raise ValueError("zero requires a verified complete and empty import")
        return self


class CatalogChange(WireModel):
    dedupe_id: Id
    event_id: Id | None
    venue_id: Id | None
    old_version: Revision | None
    new_version: Revision
    changed_fields: list[Id]
    occurred_at: UtcInstant
