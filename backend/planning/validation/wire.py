"""W0 v1 boundary adapters for the shared edit and optimizer validation ports."""

from collections.abc import Mapping
from dataclasses import replace

from contracts.v1.catalog import SportsEvent, Venue
from contracts.v1.common import AssignmentRef as WireRef, TimeWindow
from contracts.v1.planning import (
    Eligibility as WireEligibility, FixedCommitment as WireFixed, PlanInput, Reason,
    RoutePoint, TimelineInterval, Validation as WireValidation,
)

from backend.planning.timeline.policy import POLICY_VERSION, Policy
from backend.planning.validation.validator import FixedCommitment, Plan, Snapshot, Validation, validate
from backend.planning.windows.eligibility import AssignmentRef, EventFacts, evaluate
from backend.routing.matrix.models import Estimate
from backend.routing.matrix.wire import read_estimate, read_point, write_estimate


def read_ref(ref: WireRef) -> AssignmentRef:
    return AssignmentRef(ref.event_id, ref.session_id)


def write_ref(ref: AssignmentRef) -> WireRef:
    return WireRef(event_id=ref.event_id, session_id=ref.session_id)


def read_policy(policy) -> Policy:
    if policy.version != POLICY_VERSION:
        raise ValueError("unsupported drive policy version")
    return Policy(policy.max_daily_drive_hours, policy.minimum_rest_hours, policy.max_duty_span_hours,
                  policy.break_after_seconds, policy.break_duration_seconds,
                  policy.contingency_floor_seconds, policy.contingency_percent)


def read_fixed(fixed: WireFixed) -> FixedCommitment:
    origin = RoutePoint(id=None, point=fixed.from_point, coordinate_version=None)
    destination = RoutePoint(id=None, point=fixed.to_point, coordinate_version=None)
    return FixedCommitment(fixed.id, fixed.mode, read_point(origin), read_point(destination), fixed.from_zone,
                           fixed.to_zone, fixed.departure_utc, fixed.arrival_utc, fixed.boarding_margin_seconds,
                           fixed.arrival_margin_seconds, fixed.expense_id, fixed.billable, fixed.locked)


def read_plan(plan: PlanInput, *, departure_by_anchor=None, prior=None) -> Plan:
    selections = plan.selections
    return Plan(
        origin=read_point(plan.origin), trip_zone=plan.origin_time_zone,
        available_from=plan.availability.from_utc, available_until=plan.availability.until_utc,
        ordered=tuple(map(read_ref, plan.ordered_refs)), policy=read_policy(plan.policy),
        required=frozenset(map(read_ref, (*selections.required, *plan.locked_refs))),
        preferred=frozenset(map(read_ref, selections.preferred)) - frozenset(map(read_ref, plan.locked_refs)),
        excluded=frozenset(map(read_ref, selections.excluded)),
        final=read_ref(selections.final_ref) if selections.final_ref else None,
        fixed=tuple(map(read_fixed, plan.fixed_commitments)), departure_by_anchor=departure_by_anchor or {},
        prior=prior,
    )


def read_event(ref: AssignmentRef, event: SportsEvent | None, venues: Mapping[str, Venue],
               *, valid_until=None) -> EventFacts | None:
    if event is None or event.id != ref.event_id:
        return None
    if ref.session_id is None:
        if event.kind == "tournament":
            return None
        slot = event
    else:
        slot = next((session for session in event.sessions
                     if session.id == ref.session_id and session.event_id == event.id), None)
        if slot is None:
            return None
    venue = venues.get(slot.venue_id)
    point = zone = None
    if venue and venue.resolution in {"matched", "created"}:
        coordinates = venue.routable_point or venue.point
        if coordinates:
            point = read_point(RoutePoint(id=venue.id, point=coordinates, coordinate_version=venue.coordinate_version))
            zone = venue.time_zone
    return EventFacts(ref, str(event.revision), event.sport_id, slot.start_utc, slot.end_utc,
                      slot.time_confidence, event.status, point, zone, event.verified_at,
                      valid_until=valid_until, conditional=event.conditional)


def eligibility_v1(ref, event, venues, assignment_state, as_of, *, override=None, valid_until=None):
    key = read_ref(ref)
    outcome = evaluate(key, read_event(key, event, venues, valid_until=valid_until), assignment_state, as_of, override)
    return WireEligibility(ref=ref, status=outcome.status, as_of=as_of,
                           reasons=[Reason(code=code, message=code, refs=[ref]) for code in outcome.reasons])


def write_validation(result: Validation) -> WireValidation:
    def reason(value):
        details = [part for part in (value.commitment_id, value.reason) if part]
        return Reason(code=value.code, message=" / ".join(details) or value.code,
                      refs=[write_ref(ref) for ref in value.refs])

    kinds = {"work_buffer": "work", "margin": "contingency"}
    timeline = [
        TimelineInterval(start_utc=item.start, end_utc=item.end, kind=kinds.get(item.kind, item.kind),
                         display_zone=item.display_zone, provenance=item.source,
                         ref=write_ref(item.assignment_ref) if item.assignment_ref else None,
                         distance_meters=item.distance_meters, billable=item.billable)
        for item in result.timeline
    ]
    return WireValidation(
        status=result.status, validator_version=result.validator_version, timeline=timeline,
        leg_estimates=[write_estimate(edge) for edge in result.road_legs],
        assignment_windows=[TimeWindow(from_utc=item.arrival, until_utc=item.release) for item in result.windows],
        minimum_slack_seconds=min(result.slack_seconds, default=None),
        metrics=dict(result.metrics), violations=[reason(item) for item in result.violations],
        warnings=[reason(item) for item in result.warnings],
    )


def prepare_v1(plan, *, events, venues, estimates, as_of, network_version, assignment_states=None,
               overrides=None, valid_until=None, expected_revisions=None, expiry_by_pair=None,
               travel_overrides=(), departure_by_anchor=None, prior=None, road_as_of=None, window_rules=None):
    """Build one set of pure inputs for the editor, optimizer and finance timeline."""
    domain = read_plan(plan, departure_by_anchor=departure_by_anchor, prior=prior)
    expiry_by_pair = expiry_by_pair or {}
    valid_until = valid_until or {}
    refs = dict.fromkeys((*domain.ordered, *domain.required))
    revisions = expected_revisions or {}
    pinned_revisions = {}
    facts = {}
    for ref in refs:
        observation = read_event(ref, events.get(ref.event_id), venues, valid_until=valid_until.get(ref.event_id))
        if observation is not None:
            facts[ref] = observation
        revision = revisions.get(ref, revisions.get(ref.event_id))
        if revision is not None:
            pinned_revisions[ref] = str(revision)
    road = {}
    for observation in (*estimates, *travel_overrides):
        edge = observation if isinstance(observation, Estimate) else read_estimate(observation)
        if edge.pair in expiry_by_pair:
            edge = replace(edge, expires_at=expiry_by_pair[edge.pair])
        road[edge.pair] = edge
    snapshot_kwargs = {"window_rules": window_rules} if window_rules is not None else {}
    snapshot = Snapshot(as_of, network_version, facts, assignment_states or {}, overrides or {},
                        expected_revisions=pinned_revisions,
                        road_as_of=road_as_of, **snapshot_kwargs)
    return domain, snapshot, road


def validate_v1(plan, **inputs):
    return write_validation(validate(*prepare_v1(plan, **inputs)))
