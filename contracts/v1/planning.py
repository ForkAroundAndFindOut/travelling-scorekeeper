from typing import Annotated, Literal

from pydantic import Field, StrictInt, model_validator

from .common import AssignmentRef, Cents, Count, Id, Meters, Point, Revision, Seconds, TimeWindow, TimeZone, UtcInstant, WireModel

AssignmentStatus = Literal["unassessed", "available", "requested", "confirmed", "unavailable", "completed"]
Objective = Literal["balanced", "max_earnings", "min_driving"]


class RoutePoint(WireModel):
    id: Id | None
    point: Point
    coordinate_version: Revision | None


class TravelPair(WireModel):
    origin: RoutePoint
    destination: RoutePoint
    mode: Literal["drive"] = "drive"


class RoadEstimate(WireModel):
    pair: TravelPair
    status: Literal["ok", "no_route", "out_of_coverage", "unavailable"]
    duration_seconds: Seconds | None
    distance_meters: Meters | None
    source: Id
    calculated_at: UtcInstant
    network_version: Id
    reason: str | None = None

    @model_validator(mode="after")
    def check_metrics(self):
        if (self.duration_seconds is None) != (self.distance_meters is None):
            raise ValueError("duration and distance must both be supplied or both be null")
        if (self.status == "ok") != (self.duration_seconds is not None):
            raise ValueError("only a successful estimate carries duration and distance")
        return self


class FixedCommitment(WireModel):
    id: Id
    mode: Literal["flight", "rail", "custom"]
    from_point: Point
    to_point: Point
    from_zone: TimeZone
    to_zone: TimeZone
    departure_utc: UtcInstant
    arrival_utc: UtcInstant
    boarding_margin_seconds: Seconds
    arrival_margin_seconds: Seconds
    expense_id: Id | None
    billable: bool
    locked: bool


class TravelEstimateBatch(WireModel):
    pairs: list[TravelPair]
    network_version: Id


class TravelEstimateResponse(WireModel):
    estimates: list[RoadEstimate]


class Policy(WireModel):
    version: Id = "drive-v1"
    max_daily_drive_hours: Annotated[Count, Field(ge=1, le=16)] = 12
    minimum_rest_hours: Annotated[Count, Field(ge=1)] = 8
    max_duty_span_hours: Annotated[Count, Field(ge=1)] | None = None
    break_after_seconds: Seconds = 7200
    break_duration_seconds: Seconds = 900
    contingency_floor_seconds: Seconds = 900
    contingency_percent: Count = 20


class SelectionSet(WireModel):
    required: list[AssignmentRef]
    preferred: list[AssignmentRef]
    excluded: list[AssignmentRef]
    final_ref: AssignmentRef | None

    @model_validator(mode="after")
    def check_refs(self):
        refs = [ref.key() for group in (self.required, self.preferred, self.excluded) for ref in group]
        if len(refs) != len(set(refs)):
            raise ValueError("selections must be disjoint and unique")
        if self.final_ref and self.final_ref not in self.required:
            raise ValueError("the terminal ref must be required")
        return self


class PlanInput(WireModel):
    origin: RoutePoint
    origin_time_zone: TimeZone
    availability: TimeWindow
    planning_time_zone: TimeZone
    filters: dict[str, object]
    search_scope: dict[str, object]
    policy: Policy = Field(default_factory=Policy)
    profile_id: Id | None
    ordered_refs: list[AssignmentRef]
    fixed_commitments: list[FixedCommitment]
    selections: SelectionSet
    action: Literal["generate", "improve", "find_more", "explore"]
    locked_refs: list[AssignmentRef] = Field(default_factory=list)
    draft_id: Id | None = None
    draft_version: Revision | None = None


class Reason(WireModel):
    code: Id
    message: str
    refs: list[AssignmentRef] = Field(default_factory=list)


class Eligibility(WireModel):
    ref: AssignmentRef
    status: Literal["eligible", "ineligible", "unresolved"]
    as_of: UtcInstant
    reasons: list[Reason]


class TransitionState(WireModel):
    location: RoutePoint
    release_utc: UtcInstant
    driving_day_seconds: dict[str, Seconds]
    continuous_drive_seconds: Seconds
    rest_history: list[TimeWindow]
    fixed_progress: Count
    required_progress: list[AssignmentRef]


class TimelineInterval(WireModel):
    start_utc: UtcInstant
    end_utc: UtcInstant
    kind: Literal["work", "drive", "contingency", "break", "transit", "wait", "rest"]
    display_zone: TimeZone
    provenance: Id
    ref: AssignmentRef | None = None
    distance_meters: Meters | None = None
    billable: bool = False


class Validation(WireModel):
    status: Literal["feasible", "infeasible", "indeterminate"]
    validator_version: Id
    timeline: list[TimelineInterval]
    leg_estimates: list[RoadEstimate]
    assignment_windows: list[TimeWindow]
    minimum_slack_seconds: StrictInt | None
    metrics: dict[str, Seconds]
    violations: list[Reason]
    warnings: list[Reason]


class MoneyLine(WireModel):
    id: Id
    kind: Id
    label: str
    amount_cents: Cents | None
    unit: Id
    valuation: Literal["forecast", "actual", "unknown"]
    ref: AssignmentRef | None = None


class MissingLine(WireModel):
    expense_line_id: Id
    kind: Id
    reason: str
    ref: AssignmentRef | None = None


class Ledger(WireModel):
    finance_version: Id
    status: Literal["known", "estimated", "incomplete"]
    work_pay_cents: Cents
    travel_pay_cents: Cents
    reimbursement_cents: Cents
    gross_cents: Cents
    operating_cost_cents: Cents
    known_expense_cents: Cents
    net_cents: Cents | None
    billable_seconds: Seconds
    committed_seconds: Seconds
    net_per_committed_hour_cents: Cents | None
    lines: list[MoneyLine]
    missing_lines: list[MissingLine]
    assumptions: list[str]


class PlanSnapshot(WireModel):
    schema_version: Literal["v1"] = "v1"
    as_of: UtcInstant
    data_watermark: Id
    event_revisions: dict[str, Revision]
    point_versions: dict[str, Revision]
    road_estimates: list[RoadEstimate]
    network_version: Id
    validator_version: Id
    finance_version: Id
    profile_version: Id
    objective_version: Id
    tie_policy_version: Id
    rejected_refs: list[Eligibility]
    search_limits: dict[str, Count]
    dependency_fingerprint: Id


class ItineraryDraft(WireModel):
    id: Id
    owner_id: Id
    version: Revision
    name: str
    input: PlanInput
    travel_overrides: list[RoadEstimate]
    assumptions: list[str]
    last_validation: Validation | None
    last_ledger: Ledger | None


class Adoption(WireModel):
    job_id: Id
    result_id: Id
    target_draft_id: Id | None
    expected_draft_version: Revision | None
    preview_fingerprint: Id
    idempotency_key: Id


class OptimizationRequest(WireModel):
    input: PlanInput
    objective: Literal["compare", "balanced", "max_earnings", "min_driving"] = "compare"
    requested_count: Annotated[Count, Field(ge=1, le=20)] = 3
    idempotency_key: Id


class OptimizationResult(WireModel):
    id: Id
    ordered_refs: list[AssignmentRef]
    validation: Validation
    ledger: Ledger
    terminal_region: Id
    corridor_cells: list[Id]
    excluded_preferences: list[Reason]


class OptimizationJob(WireModel):
    id: Id
    status: Literal["queued", "running", "completed", "failed"]
    outcome: Literal["complete", "partial", "no_feasible_route"] | None
    snapshot: PlanSnapshot
    results: list[OptimizationResult]
    preset_results: dict[Objective, list[Id]]
    incomplete_result_ids: list[Id]
    reasons: list[Reason]


class RevisionReview(WireModel):
    revision: Revision
    approved_snapshot: PlanSnapshot
    approved_validation: Validation
    approved_ledger: Ledger
    assessment_status: Literal["current", "pending", "stale"]
    assessed_at: UtcInstant | None
    current_validation: Validation | None
    current_ledger: Ledger | None
    review_token: Id
