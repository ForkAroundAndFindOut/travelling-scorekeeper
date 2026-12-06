"""W0 v1 integration boundary for plans, W4 roads, W5 validation and W7 pricing."""

import hashlib

from pydantic import Field

from contracts.v1.common import AssignmentRef, Point as WirePoint, TimeWindow
from contracts.v1.planning import (
    Eligibility as WireEligibility, FixedCommitment as WireFixed, Ledger as WireLedger, OptimizationJob,
    OptimizationRequest, OptimizationResult, PlanInput, PlanSnapshot, Policy, Reason as WireReason,
    RoadEstimate, RoutePoint, SelectionSet, TravelPair, Validation as WireValidation,
)

from .jobs import JobView
from .models import (
    Document, DraftContext, FixedCommitment, Ledger, Limits, Location, MissingLine, Model, OverlayLeg,
    Plan, Point, Reason, Ref, ResultGroup, Road, SearchRequest, Validation, Versions,
)
from .snapshot import arrival_after, departure_for


class SubmitRequest(OptimizationRequest):
    idempotency_key: str = Field(min_length=1, max_length=200, pattern=r"\S")
    expected_expense_version: str | None = Field(default=None, min_length=1)


class SearchDetails(Model):
    versions: Versions
    groups: tuple[ResultGroup, ...]
    expansions: int
    eligible_candidates: int
    admitted_candidates: int
    feasible_routes_found: int
    incomplete_routes_found: int
    reasons: tuple[Reason, ...]
    draft: DraftContext | None


class RouteDetails(Model):
    legs: tuple[OverlayLeg, ...]
    projected: bool
    confirmed_assignments: int
    projected_assignments: int
    drive_seconds: int
    distance_meters: int
    low_slack_connections: int
    preferred_stop_count: int
    corridor_known: bool


class JobResponse(OptimizationJob):
    search: SearchDetails | None
    route_details: dict[str, RouteDetails]
    failure_code: str | None


def _ref(ref: AssignmentRef) -> Ref:
    return Ref(event_id=ref.event_id, session_id=ref.session_id)


def _wire_ref(ref: Ref) -> AssignmentRef:
    return AssignmentRef(event_id=ref.event_id, session_id=ref.session_id)


def from_route_point(point: RoutePoint) -> Location:
    value = Point(latitude=point.point.latitude, longitude=point.point.longitude)
    identifier = point.id
    if identifier is None:
        key = f"{value.latitude},{value.longitude}".encode("ascii")
        identifier = "ephemeral:" + hashlib.sha256(key).hexdigest()[:24]
    return Location(id=identifier, coordinate_version=point.coordinate_version, point=value, ephemeral=point.id is None)


def to_route_point(location: Location) -> RoutePoint:
    return RoutePoint(id=None if location.ephemeral else location.id, coordinate_version=location.coordinate_version,
                      point=WirePoint(latitude=location.point.latitude, longitude=location.point.longitude))


def from_wire_request(request: SubmitRequest, limits: Limits) -> SearchRequest:
    source = request.input
    if (source.draft_id is None) != (source.draft_version is None):
        raise ValueError("draftId and draftVersion must be supplied together")
    draft = DraftContext(draft_id=source.draft_id, version=source.draft_version) if source.draft_id is not None else None
    fixed = tuple(
        FixedCommitment(
            id=item.id, start_utc=item.departure_utc,
            departure=from_route_point(RoutePoint(id=None, coordinate_version=None, point=item.from_point)),
            arrival=from_route_point(RoutePoint(id=None, coordinate_version=None, point=item.to_point)),
            commitment=Document.from_value(item.model_dump(mode="json", by_alias=True)),
        )
        for item in source.fixed_commitments if item.locked
    )
    selections = source.selections
    locked_refs = source.locked_refs
    if source.action == "find_more":
        if locked_refs and locked_refs != source.ordered_refs:
            raise ValueError("find_more must lock every existing assignment in order")
        locked_refs = source.ordered_refs
    plan = Plan(
        origin=from_route_point(source.origin), available_from_utc=source.availability.from_utc,
        available_until_utc=source.availability.until_utc, origin_time_zone=source.origin_time_zone,
        planning_time_zone=source.planning_time_zone, profile_id=source.profile_id,
        filters=Document.from_value(source.filters), search_scope=Document.from_value(source.search_scope),
        policy=Document.from_value(source.policy.model_dump(mode="json", by_alias=True)),
        required_refs=tuple(map(_ref, selections.required)), excluded_refs=tuple(map(_ref, selections.excluded)),
        preferred_refs=tuple(map(_ref, selections.preferred)),
        final_ref=_ref(selections.final_ref) if selections.final_ref else None,
        ordered_refs=tuple(map(_ref, source.ordered_refs)), fixed=fixed,
        locked_refs=tuple(map(_ref, locked_refs)), action=source.action, draft=draft,
    )
    return SearchRequest(plan=plan, objective=request.objective, expected_expense_version=request.expected_expense_version,
                         limits=limits.model_copy(update={"max_results_per_preset": request.requested_count}))


def to_plan_input(plan: Plan, ordered_refs: tuple[Ref, ...] | None = None) -> PlanInput:
    return PlanInput(
        origin=to_route_point(plan.origin), origin_time_zone=plan.origin_time_zone or plan.planning_time_zone,
        availability=TimeWindow(from_utc=plan.available_from_utc, until_utc=plan.available_until_utc),
        planning_time_zone=plan.planning_time_zone, filters=plan.filters.value(), search_scope=plan.search_scope.value(),
        policy=Policy.model_validate(plan.policy.value()), profile_id=plan.profile_id,
        ordered_refs=list(map(_wire_ref, plan.ordered_refs if ordered_refs is None else ordered_refs)),
        fixed_commitments=[WireFixed.model_validate(item.commitment.value()) for item in plan.fixed],
        selections=SelectionSet(
            required=list(map(_wire_ref, plan.required_refs)), preferred=list(map(_wire_ref, plan.preferred_refs)),
            excluded=list(map(_wire_ref, plan.excluded_refs)), final_ref=_wire_ref(plan.final_ref) if plan.final_ref else None,
        ),
        action=plan.action, locked_refs=list(map(_wire_ref, plan.locked_refs)),
        draft_id=plan.draft.draft_id if plan.draft else None, draft_version=plan.draft.version if plan.draft else None,
    )


def from_wire_road(estimate: RoadEstimate, origin: Location, destination: Location,
                   *, geometry: tuple[Point, ...] = ()) -> Road:
    if estimate.pair.origin != to_route_point(origin) or estimate.pair.destination != to_route_point(destination):
        raise ValueError("the returned road estimate uses different directed endpoints")
    return Road(
        from_key=origin.key, to_key=destination.key, network_version=estimate.network_version,
        status=estimate.status, duration_seconds=estimate.duration_seconds, distance_meters=estimate.distance_meters,
        geometry=geometry, estimate=Document.from_value(estimate.model_dump(mode="json", by_alias=True)),
    )


def _domain_reason(reason: WireReason) -> Reason:
    return Reason(code=reason.code, message=reason.message, refs=tuple(map(_ref, reason.refs)))


def from_wire_validation(
    validation: WireValidation, *, drive_seconds: int, distance_meters: int,
    connection_slack_seconds: tuple[int, ...], pricing_inputs: Document | None = None,
) -> Validation:
    if validation.minimum_slack_seconds != min(connection_slack_seconds, default=None):
        raise ValueError("W5 slack metrics do not match its validated timeline")
    return Validation(
        status=validation.status, travel_seconds=drive_seconds, distance_meters=distance_meters,
        connection_slack_seconds=connection_slack_seconds, reasons=tuple(map(_domain_reason, validation.violations)),
        timeline=Document.from_value(validation.model_dump(mode="json", by_alias=True)), pricing_inputs=pricing_inputs,
    )


def from_wire_ledger(
    ledger: WireLedger, *, unpaid_driving_seconds: int, confirmed_assignments: int,
    projected_assignments: int, projected: bool,
) -> Ledger:
    return Ledger(
        status=ledger.status, net_cents=ledger.net_cents, unpaid_driving_seconds=unpaid_driving_seconds,
        confirmed_assignments=confirmed_assignments, projected_assignments=projected_assignments, projected=projected,
        known_subtotals=(
            ("workPayCents", ledger.work_pay_cents), ("travelPayCents", ledger.travel_pay_cents),
            ("reimbursementCents", ledger.reimbursement_cents), ("grossCents", ledger.gross_cents),
            ("operatingCostCents", ledger.operating_cost_cents), ("knownExpenseCents", ledger.known_expense_cents),
        ),
        missing_lines=tuple(MissingLine(id=line.expense_line_id, kind=line.kind, reason=line.reason,
                                        assignment_ref=_ref(line.ref) if line.ref else None)
                            for line in ledger.missing_lines),
        detail=Document.from_value(ledger.model_dump(mode="json", by_alias=True)),
    )


def _wire_reason(reason: Reason) -> WireReason:
    return WireReason(code=reason.code, message=reason.message, refs=list(map(_wire_ref, reason.refs)))


def to_wire_job(view: JobView) -> JobResponse:
    manifest = view.manifest
    inputs = manifest.inputs
    versions = inputs.versions
    plan = manifest.request.plan
    comparison = view.comparison
    locations = [plan.origin, *(candidate.venue for candidate in inputs.candidates if candidate.venue),
                 *(location for anchor in plan.fixed for location in (departure_for(anchor), arrival_after(anchor)))]
    completed = comparison.results if comparison else ()
    selected_pairs = {(leg.from_location.key, leg.to_location.key)
                      for route in completed for leg in route.legs if leg.fixed_id is None}
    road_estimates = [
        RoadEstimate.model_validate(road.estimate.value()) for road in manifest.roads
        if (road.from_key, road.to_key) in selected_pairs and road.estimate.json_text != "{}"
    ]
    snapshot = PlanSnapshot(
        as_of=inputs.as_of, data_watermark=versions.data_watermark,
        event_revisions={candidate.ref.event_id: candidate.event_revision for candidate in inputs.candidates},
        point_versions={location.id: location.coordinate_version for location in locations
                        if location.coordinate_version is not None and not location.ephemeral},
        road_estimates=road_estimates, network_version=versions.network_version, validator_version=versions.validator_version,
        finance_version=versions.finance_version, profile_version=versions.profile_version,
        objective_version=versions.objective_policy_version, tie_policy_version=versions.tie_policy_version,
        rejected_refs=[WireEligibility(ref=_wire_ref(item.ref), status=item.status, as_of=inputs.as_of,
                                      reasons=list(map(_wire_reason, item.reasons))) for item in manifest.rejected],
        search_limits={**manifest.request.limits.model_dump(by_alias=True, exclude={"wall_seconds"}),
                       "wallMilliseconds": int(manifest.request.limits.wall_seconds * 1000)},
        dependency_fingerprint=view.snapshot_id,
    )
    results = []
    route_details = {}
    for route in completed:
        results.append(OptimizationResult(
            id=route.id, ordered_refs=list(map(_wire_ref, route.ordered_refs)),
            validation=WireValidation.model_validate(route.validation.timeline.value()),
            ledger=WireLedger.model_validate(route.ledger.detail.value()),
            terminal_region=route.terminal_region or f"{route.terminal_cell[0]}:{route.terminal_cell[1]}",
            corridor_cells=[f"{x}:{y}" for x, y in route.corridor_cells or ()],
            excluded_preferences=list(map(_wire_reason, route.omitted_preferences)),
        ))
        route_details[route.id] = RouteDetails(
            legs=route.legs, projected=route.ledger.projected, confirmed_assignments=route.ledger.confirmed_assignments,
            projected_assignments=route.ledger.projected_assignments, drive_seconds=route.validation.travel_seconds,
            distance_meters=route.validation.distance_meters, low_slack_connections=route.low_slack_count,
            preferred_stop_count=route.preferred_stop_count, corridor_known=route.corridor_cells is not None,
        )
    return JobResponse(
        id=view.id, status=view.status, outcome=comparison.status if comparison else None, snapshot=snapshot,
        results=results, preset_results={group.preset: list(group.result_ids) for group in comparison.groups}
        if comparison else {}, incomplete_result_ids=list(comparison.incomplete_result_ids) if comparison else [],
        reasons=list(map(_wire_reason, comparison.reasons)) if comparison else [], route_details=route_details,
        failure_code=view.failure_code,
        search=SearchDetails(
            versions=versions, groups=comparison.groups, expansions=comparison.expansions,
            eligible_candidates=comparison.eligible_candidates, admitted_candidates=comparison.admitted_candidates,
            feasible_routes_found=comparison.feasible_routes_found, incomplete_routes_found=comparison.incomplete_routes_found,
            reasons=comparison.reasons, draft=comparison.draft,
        ) if comparison else None,
    )
