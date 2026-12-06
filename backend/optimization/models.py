"""W8's internal, immutable inputs and public comparison projections."""

from datetime import datetime, timedelta
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, field_validator, model_validator
from pydantic.alias_generators import to_camel


BASELINE = "0149f23d0eafaf2bef204d020e050ec4c7aadf28"
OBJECTIVE_POLICY = "objectives-v1"
TIE_POLICY = "ordered-assignment-ref-v1"
SEARCH_POLICY = "w8-expansion-v1"
PRESETS = ("balanced", "max_earnings", "min_driving")
Preset = Literal["balanced", "max_earnings", "min_driving"]
Objective = Literal["compare", "balanced", "max_earnings", "min_driving"]
Action = Literal["generate", "improve", "find_more", "explore"]
Cell = tuple[int, int]
_JSON_VALUE = TypeAdapter(JsonValue)


class Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True, alias_generator=to_camel)


class Document(Model):
    """Keep opaque port inputs and outputs as immutable JSON, including nested values."""

    json_text: str = "{}"

    @classmethod
    def from_value(cls, value: JsonValue) -> "Document":
        return cls(json_text=json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False))

    def value(self) -> JsonValue:
        return _JSON_VALUE.validate_json(self.json_text)


def utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise ValueError("expected a UTC instant")
    return value


class Ref(Model):
    event_id: str = Field(min_length=1)
    session_id: str | None = Field(default=None, min_length=1)

    @property
    def key(self) -> tuple[str, str]:
        return (self.event_id, self.session_id or "")


class Point(Model):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class Location(Model):
    id: str = Field(min_length=1)
    coordinate_version: int | None = Field(ge=1)
    point: Point
    ephemeral: bool = False

    @property
    def key(self) -> tuple[str, str]:
        version = self.coordinate_version
        return self.id, str(version) if version is not None else f"{self.point.latitude},{self.point.longitude}"


class DraftContext(Model):
    draft_id: str = Field(min_length=1)
    version: int = Field(ge=1)


class Reason(Model):
    code: str
    message: str
    refs: tuple[Ref, ...] = ()
    fixed_ids: tuple[str, ...] = ()
    from_location: Location | None = None
    to_location: Location | None = None


class Candidate(Model):
    ref: Ref
    event_revision: int = Field(ge=1)
    start_utc: datetime | None = None
    venue: Location | None = None
    physical_site_id: str | None = None
    terminal_region: str | None = None
    facts: Document = Field(default_factory=Document)
    assignment_state: Document = Field(default_factory=Document)
    override: Document = Field(default_factory=Document)

    @field_validator("start_utc")
    @classmethod
    def utc_start(cls, value: datetime | None) -> datetime | None:
        return utc(value) if value else None


class FixedCommitment(Model):
    id: str
    start_utc: datetime
    departure: Location
    arrival: Location
    commitment: Document
    _check_utc = field_validator("start_utc")(utc)


class Plan(Model):
    origin: Location
    available_from_utc: datetime
    available_until_utc: datetime
    planning_time_zone: str
    origin_time_zone: str | None = None
    profile_id: str | None = None
    ordered_refs: tuple[Ref, ...] = ()
    filters: Document = Field(default_factory=Document)
    search_scope: Document
    policy: Document
    required_refs: tuple[Ref, ...] = ()
    preferred_refs: tuple[Ref, ...] = ()
    excluded_refs: tuple[Ref, ...] = ()
    final_ref: Ref | None = None
    fixed: tuple[FixedCommitment, ...] = ()
    locked_refs: tuple[Ref, ...] = ()
    action: Action = "generate"
    draft: DraftContext | None = None
    _check_utc = field_validator("available_from_utc", "available_until_utc")(utc)

    @model_validator(mode="after")
    def check_selections(self) -> "Plan":
        required, preferred, excluded = map(set, (self.required_refs, self.preferred_refs, self.excluded_refs))
        if self.available_from_utc >= self.available_until_utc:
            raise ValueError("availability must be increasing")
        if required & preferred or required & excluded or preferred & excluded:
            raise ValueError("selection lists must be disjoint")
        if self.final_ref and self.final_ref not in required:
            raise ValueError("final_ref must be required")
        if set(self.locked_refs) & excluded:
            raise ValueError("locked stops cannot be excluded")
        if len(set(self.locked_refs)) != len(self.locked_refs):
            raise ValueError("locked stops must be unique")
        if len({item.id for item in self.fixed}) != len(self.fixed):
            raise ValueError("fixed commitment IDs must be unique")
        if self.action != "find_more" and self.locked_refs:
            raise ValueError("only find_more locks existing assignment order")
        if self.action in ("improve", "find_more") and self.draft is None:
            raise ValueError("editor actions require an originating draft version")
        if self.action == "explore" and self.draft is not None:
            raise ValueError("explore starts from the original search")
        return self


class Limits(Model):
    max_optional_candidates: int = Field(default=150, ge=0, le=500)
    max_expansions: int = Field(default=20_000, ge=1, le=200_000)
    max_results_per_preset: int = Field(default=3, ge=1, le=20)
    wall_seconds: float = Field(default=15, gt=0, le=60)


class SearchRequest(Model):
    plan: Plan
    objective: Objective = "compare"
    limits: Limits = Field(default_factory=Limits)
    expected_expense_version: str | None = None

    @property
    def explicit_refs(self) -> tuple[Ref, ...]:
        plan = self.plan
        return tuple(sorted(set(plan.required_refs + plan.preferred_refs + plan.excluded_refs + plan.locked_refs),
                            key=lambda ref: ref.key))


class Versions(Model):
    schema_version: str
    catalog_version: str
    data_watermark: str
    network_version: str
    validator_version: str
    finance_version: str
    profile_version: str
    assignment_version: str
    expense_version: str
    objective_policy_version: str = OBJECTIVE_POLICY
    tie_policy_version: str = TIE_POLICY
    search_policy_version: str = SEARCH_POLICY


class Road(Model):
    from_key: tuple[str, str]
    to_key: tuple[str, str]
    network_version: str
    status: Literal["ok", "no_route", "out_of_coverage", "unavailable"]
    duration_seconds: int | None = Field(default=None, ge=0)
    distance_meters: int | None = Field(default=None, ge=0)
    geometry: tuple[Point, ...] = ()
    estimate: Document = Field(default_factory=Document)

    @model_validator(mode="after")
    def check_metrics(self) -> "Road":
        if self.status == "ok" and (self.duration_seconds is None or self.distance_meters is None):
            raise ValueError("an ok road requires both metrics")
        if self.status != "ok" and (self.duration_seconds is not None or self.distance_meters is not None or self.geometry):
            raise ValueError("a failed road cannot supply metrics or geometry")
        return self


class SnapshotInputs(Model):
    as_of: datetime
    versions: Versions
    candidates: tuple[Candidate, ...]
    exclusions: tuple[Reason, ...] = ()
    profile: Document
    expenses: Document
    _check_utc = field_validator("as_of")(utc)


class Manifest(Model):
    request: SearchRequest
    inputs: SnapshotInputs
    roads: tuple[Road, ...]
    rejected: tuple["Rejected", ...] = ()


class Eligibility(Model):
    status: Literal["eligible", "ineligible", "unresolved"]
    reasons: tuple[Reason, ...] = ()


class Rejected(Model):
    ref: Ref
    status: Literal["ineligible", "unresolved"]
    reasons: tuple[Reason, ...]


class MissingLine(Model):
    id: str
    kind: str
    reason: str
    assignment_ref: Ref | None = None


class Ledger(Model):
    status: Literal["known", "estimated", "incomplete"]
    net_cents: int | None
    unpaid_driving_seconds: int = Field(ge=0)
    confirmed_assignments: int = Field(default=0, ge=0)
    projected_assignments: int = Field(default=0, ge=0)
    projected: bool = True
    known_subtotals: tuple[tuple[str, int], ...] = ()
    missing_lines: tuple[MissingLine, ...] = ()
    detail: Document = Field(default_factory=Document)

    @model_validator(mode="after")
    def check_net(self) -> "Ledger":
        if (self.status == "incomplete") != (self.net_cents is None):
            raise ValueError("incomplete pricing requires null net")
        if self.status != "incomplete" and self.missing_lines:
            raise ValueError("comparable pricing cannot have missing lines")
        return self


class Validation(Model):
    status: Literal["feasible", "infeasible", "indeterminate"]
    travel_seconds: int = Field(default=0, ge=0)
    distance_meters: int = Field(default=0, ge=0)
    connection_slack_seconds: tuple[int, ...] = ()
    reasons: tuple[Reason, ...] = ()
    timeline: Document = Field(default_factory=Document)
    pricing_inputs: Document | None = None


class OverlayLeg(Model):
    from_location: Location
    to_location: Location
    fixed_id: str | None = None
    network_version: str


class Route(Model):
    id: str
    ordered_refs: tuple[Ref, ...]
    venue_ids: tuple[str, ...]
    legs: tuple[OverlayLeg, ...]
    terminal_region: str | None
    terminal_cell: Cell
    route_bucket: Cell
    corridor_cells: tuple[Cell, ...] | None
    preferred_stop_count: int
    omitted_preferences: tuple[Reason, ...]
    validation: Validation
    ledger: Ledger

    @property
    def low_slack_count(self) -> int:
        return sum(slack < 1_800 for slack in self.validation.connection_slack_seconds)

    @property
    def minimum_slack(self) -> int | None:
        return min(self.validation.connection_slack_seconds, default=None)


class ResultGroup(Model):
    preset: Preset
    result_ids: tuple[str, ...]
    opportunity_floor: int = 1
    relaxed_floor: bool = False


class Comparison(Model):
    snapshot_id: str
    versions: Versions
    as_of: datetime
    draft: DraftContext | None
    status: Literal["complete", "partial", "no_feasible_route"]
    groups: tuple[ResultGroup, ...]
    results: tuple[Route, ...]
    incomplete_result_ids: tuple[str, ...]
    reasons: tuple[Reason, ...]
    search_limits: Limits
    expansions: int
    eligible_candidates: int
    admitted_candidates: int
    feasible_routes_found: int
    incomplete_routes_found: int
