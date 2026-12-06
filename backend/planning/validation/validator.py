"""Pure eligibility, transition and itinerary validation ports."""

from dataclasses import dataclass, field, replace
from datetime import datetime
from types import MappingProxyType
from typing import Literal, Mapping
from zoneinfo import ZoneInfo

from backend.planning.timeline.allocate import (
    Segment, State, active, drive_options, duty_spans, state_order, wait_options,
)
from backend.planning.timeline.policy import ADVISORY_DUTY, HOUR, Policy, add, seconds, split_driving
from backend.planning.windows.eligibility import (
    BASKETBALL, FOOTBALL, AssignmentRef, EventFacts, Override, WorkWindow, ceil_second, evaluate,
    floor_second, instant, work_window,
)
from backend.routing.matrix.models import Estimate, Point, TravelPair

VALIDATOR_VERSION = "validator-v1"


@dataclass(frozen=True)
class FixedCommitment:
    id: str
    mode: str
    origin: Point
    destination: Point
    origin_zone: str
    destination_zone: str
    departure: datetime
    arrival: datetime
    boarding_seconds: int = 0
    arrival_seconds: int = 0
    expense_ref: str | None = None
    billable: bool = False
    locked: bool = True

    def __post_init__(self):
        if not self.id or not self.mode or instant(self.arrival) <= instant(self.departure):
            raise ValueError("fixed travel requires a valid id, mode and interval")
        object.__setattr__(self, "departure", floor_second(self.departure))
        object.__setattr__(self, "arrival", ceil_second(self.arrival))
        if any(type(value) is not int or value < 0 for value in (self.boarding_seconds, self.arrival_seconds)):
            raise ValueError("fixed travel margins must be nonnegative integer seconds")
        ZoneInfo(self.origin_zone)
        ZoneInfo(self.destination_zone)

    @property
    def start(self):
        return add(self.departure, -self.boarding_seconds)

    @property
    def end(self):
        return add(self.arrival, self.arrival_seconds)


@dataclass(frozen=True)
class Violation:
    code: str
    refs: tuple[AssignmentRef, ...] = ()
    commitment_id: str | None = None
    reason: str | None = None
    uncertain: bool = False


@dataclass(frozen=True)
class Plan:
    origin: Point
    trip_zone: str
    available_from: datetime
    available_until: datetime
    ordered: tuple[AssignmentRef, ...]
    policy: Policy = Policy()
    required: frozenset[AssignmentRef] = frozenset()
    preferred: frozenset[AssignmentRef] = frozenset()
    excluded: frozenset[AssignmentRef] = frozenset()
    final: AssignmentRef | None = None
    fixed: tuple[FixedCommitment, ...] = ()
    departure_by_anchor: Mapping[AssignmentRef | str, datetime] = field(default_factory=dict)
    prior: State | None = None

    def __post_init__(self):
        object.__setattr__(self, "available_from", ceil_second(self.available_from))
        object.__setattr__(self, "available_until", floor_second(self.available_until))
        object.__setattr__(self, "departure_by_anchor", MappingProxyType({
            key: ceil_second(at) for key, at in self.departure_by_anchor.items()
        }))
        ZoneInfo(self.trip_zone)
        if self.available_until <= self.available_from:
            raise ValueError("availability end must follow its start")
        if self.required & self.preferred or self.required & self.excluded or self.preferred & self.excluded:
            raise ValueError("selection lists must be disjoint")
        if len(self.fixed) != len({item.id for item in self.fixed}):
            raise ValueError("fixed commitment ids must be distinct")
        if self.prior is not None and (self.prior.location != self.origin
                or self.prior.trip_zone != self.trip_zone or self.prior.release != self.available_from):
            raise ValueError("prior duty state must match the plan origin, zone and available start")


@dataclass(frozen=True)
class Snapshot:
    as_of: datetime
    network_version: str
    events: Mapping[AssignmentRef, EventFacts]
    assignment_states: Mapping[AssignmentRef, str] = field(default_factory=dict)
    overrides: Mapping[AssignmentRef, Override] = field(default_factory=dict)
    window_rules: Mapping = field(default_factory=lambda: {"football": FOOTBALL, "basketball": BASKETBALL})
    expected_revisions: Mapping[AssignmentRef, str] = field(default_factory=dict)
    road_as_of: datetime | None = None

    def __post_init__(self):
        object.__setattr__(self, "as_of", instant(self.as_of))
        if self.road_as_of is not None:
            object.__setattr__(self, "road_as_of", instant(self.road_as_of))
        for name in ("events", "assignment_states", "overrides", "window_rules", "expected_revisions"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))


@dataclass(frozen=True)
class Transition:
    states: tuple[State, ...]
    violations: tuple[Violation, ...] = ()
    slack_seconds: int | None = None


@dataclass(frozen=True)
class Validation:
    status: Literal["feasible", "infeasible", "indeterminate"]
    timeline: tuple[Segment, ...] = ()
    windows: tuple[WorkWindow, ...] = ()
    violations: tuple[Violation, ...] = ()
    warnings: tuple[Violation, ...] = ()
    metrics: Mapping[str, int] = field(default_factory=dict)
    slack_seconds: tuple[int, ...] = ()
    fixed_commitments: tuple[FixedCommitment, ...] = ()
    road_legs: tuple[Estimate, ...] = ()
    validator_version: str = VALIDATOR_VERSION


def _begin(anchor):
    return anchor.start if isinstance(anchor, FixedCommitment) else anchor.arrival


def _end(anchor):
    return anchor.end if isinstance(anchor, FixedCommitment) else anchor.release


def _required_point(anchor):
    return anchor.origin if isinstance(anchor, FixedCommitment) else anchor.point


def _conflict(anchor, code, reason=None, *, uncertain=False):
    if isinstance(anchor, FixedCommitment):
        return Violation(code, commitment_id=anchor.id, reason=reason, uncertain=uncertain)
    return Violation(code, (anchor.ref,), reason=reason, uncertain=uncertain)


def _apply_anchor(state, anchor, policy):
    if isinstance(anchor, FixedCommitment):
        leg_id = "fixed:" + anchor.id
        state = active(state, anchor.departure, "margin", policy, source=anchor.mode,
                       zone=anchor.origin_zone, commitment_id=anchor.id, leg_id=leg_id)
        if state is not None:
            state = active(state, anchor.arrival, "transit", policy, source=anchor.mode,
                           zone=anchor.origin_zone, commitment_id=anchor.id,
                           expense_ref=anchor.expense_ref, billable=anchor.billable, leg_id=leg_id)
        if state is not None:
            state = active(state, anchor.end, "margin", policy, source=anchor.mode,
                           zone=anchor.destination_zone, commitment_id=anchor.id, leg_id=leg_id)
        if state is not None:
            return replace(state, location=anchor.destination, fixed_progress=(*state.fixed_progress, anchor.id))
        return None
    for until, phase in (
        (anchor.start, "setup"), (anchor.event_end or anchor.expected_release, "game"),
        (anchor.expected_release, "teardown"), (anchor.release, "overrun"),
    ):
        buffer = phase == "overrun"
        state = active(state, until, "work_buffer" if buffer else "work", policy, source=anchor.source,
                       zone=anchor.zone, assignment_ref=anchor.ref, billable=not buffer, work_phase=phase)
        if state is None:
            return None
    return replace(state, location=anchor.point, required_progress=state.required_progress | {anchor.ref})


def _resource_key(state: State):
    return (state.location, state.release, state.duty_start, state.duty_drive,
            state.continuous_drive, state.day_total(state.release), state.required_progress, state.fixed_progress)


def advance(state: State, next_anchor: WorkWindow | FixedCommitment,
            estimates: Mapping[TravelPair, Estimate], policy: Policy, *,
            network_version: str, as_of: datetime, departure: datetime | None = None) -> Transition:
    """Evaluate the same route-to-anchor transition as the full validator."""
    deadline = _begin(next_anchor)
    if state.release > deadline:
        return Transition((), (_conflict(next_anchor, "OVERLAP"),))
    pair = TravelPair(state.location, _required_point(next_anchor))
    drive, source = 0, "same_location"
    edge = Estimate(pair, "ok", 0, 0, "same_location", as_of, network_version)
    if pair.origin != pair.destination:
        edge = estimates.get(pair)
        reason = "ESTIMATE_MISSING"
        if edge is not None:
            reason = edge.reason
            if edge.pair != pair or edge.network_version != network_version:
                edge, reason = None, "ESTIMATE_VERSION_MISMATCH"
            elif not edge.is_current(as_of):
                edge, reason = None, "ESTIMATE_EXPIRED"
        if edge is None or edge.status == "unavailable":
            return Transition((), (_conflict(next_anchor, "TRAVEL_UNKNOWN", reason, uncertain=True),))
        if edge.status != "ok":
            return Transition((), (_conflict(next_anchor, edge.status.upper(), reason),))
        drive, source = edge.base_seconds, edge.source

    travel_minimum = drive + policy.contingency(drive)
    earliest_departure = state.release if departure is None else ceil_second(departure)
    if earliest_departure < state.release or add(earliest_departure, travel_minimum) > deadline:
        return Transition((), (_conflict(next_anchor, "TRAVEL_GAP"),))

    states = {}
    latest_slack = None
    arrivals = False
    leg_id = "road:" + str(len(state.road_legs) + 1)
    for moved in drive_options(state, drive, deadline, policy, source,
                               departure=None if departure is None else earliest_departure,
                               leg_id=leg_id, meters=edge.base_meters):
        arrivals = True
        for waiting in wait_options(moved, deadline, policy):
            successor = _apply_anchor(waiting, next_anchor, policy)
            if successor is not None:
                slack = seconds(moved.release, deadline)
                successor = replace(successor, road_legs=(*successor.road_legs, edge),
                                    connection_slack=(*successor.connection_slack, slack))
                key = _resource_key(successor)
                order = state_order(successor)
                if key not in states or order < states[key][0]:
                    states[key] = (order, successor)
                latest_slack = max(latest_slack or 0, slack)
    if states:
        ordered = sorted(states.values(), key=lambda item: item[0])
        return Transition(tuple(state for _, state in ordered), slack_seconds=latest_slack)
    if arrivals:
        code = "REST_LIMIT"
    elif _capacity(state, deadline, policy) < drive:
        code = "DAILY_DRIVE_LIMIT"
    else:
        minimum_breaks = max(0, (drive - 1) // policy.continuous_drive_seconds) * policy.break_seconds
        code = ("TRAVEL_GAP" if add(earliest_departure, travel_minimum + minimum_breaks) > deadline
                else "REST_LIMIT")
    return Transition((), (_conflict(next_anchor, code),))


def _capacity(state, deadline, policy):
    by_day = split_driving(state.release, deadline, ZoneInfo(state.trip_zone))
    return sum(min(duration, policy.drive_cap - (state.day_drive if day == state.driving_day else 0))
               for day, duration in by_day)


def _finish(state, plan, windows):
    drive_per_day = {}
    zone = ZoneInfo(plan.trip_zone)
    all_kinds = ("drive", "contingency", "break", "work", "work_buffer", "transit", "margin", "wait", "rest")
    metrics = dict.fromkeys((kind + "Seconds" for kind in all_kinds), 0)
    for item in state.timeline:
        metrics[item.kind + "Seconds"] += seconds(item.start, item.end)
        if item.kind == "drive":
            for day, duration in split_driving(item.start, item.end, zone):
                drive_per_day[day] = drive_per_day.get(day, 0) + duration
    metrics["elapsedSeconds"] = seconds(state.first_departure or state.release, state.release)
    metrics["maxDutySeconds"] = max(duty_spans(state), default=0)
    metrics["distanceMeters"] = sum(edge.base_meters for edge in state.road_legs)
    warnings = tuple(Violation("DUTY_ADVISORY", reason=str(duration)) for duration in duty_spans(state)
                     if duration > ADVISORY_DUTY)
    warnings += tuple(Violation("DRIVE_PREFERENCE_EXCEEDED", reason=day.isoformat())
                      for day, duration in drive_per_day.items() if duration > plan.policy.soft_daily_drive_hours * HOUR)
    return Validation("feasible", state.timeline, windows, warnings=warnings, metrics=metrics,
                      slack_seconds=state.connection_slack, fixed_commitments=plan.fixed,
                      road_legs=state.road_legs)


def validate(plan: Plan, snapshot: Snapshot, road_estimates: Mapping[TravelPair, Estimate]) -> Validation:
    violations, windows = [], []
    required = plan.required | ({plan.final} if plan.final is not None else set())
    for ref in sorted(required - set(plan.ordered), key=lambda ref: (ref.event_id, ref.session_id or "")):
        facts = snapshot.events.get(ref)
        eligibility = evaluate(ref, facts, snapshot.assignment_states.get(ref, "unassessed"),
                               snapshot.as_of, snapshot.overrides.get(ref))
        violations.append(Violation("REQUIRED_CONFLICT", (ref,), reason=",".join(eligibility.reasons)
                                    or "REQUIRED_NOT_ORDERED"))
    if plan.final is not None and plan.ordered[-1:] != (plan.final,):
        violations.append(Violation("FINAL_NOT_LAST", (plan.final,)))
    seen = set()
    for ref in plan.ordered:
        if ref in seen or ref in plan.excluded:
            violations.append(Violation("REQUIRED_CONFLICT" if ref in required else "SELECTION_CONFLICT",
                                        (ref,), reason="EXCLUDED" if ref in plan.excluded else "DUPLICATE"))
            continue
        seen.add(ref)
        facts = snapshot.events.get(ref)
        resolved = evaluate(ref, facts, snapshot.assignment_states.get(ref, "unassessed"), snapshot.as_of,
                            snapshot.overrides.get(ref))
        if ref in snapshot.expected_revisions and (facts is None
                or facts.revision != snapshot.expected_revisions[ref]):
            violations.append(Violation("EVENT_CHANGED", (ref,), uncertain=ref not in required))
            if ref in required:
                violations.append(Violation("REQUIRED_CONFLICT", (ref,), reason="EVENT_CHANGED"))
            continue
        if resolved.status != "eligible":
            violations.extend(Violation(reason, (ref,), uncertain=resolved.status == "unresolved")
                              for reason in resolved.reasons)
            if ref in required:
                violations.append(Violation("REQUIRED_CONFLICT", (ref,), reason=",".join(resolved.reasons)))
            continue
        rule = snapshot.window_rules.get(ref, snapshot.window_rules.get(facts.sport))
        if rule is None and resolved.end is None:
            violations.append(Violation("WINDOW_RULE_MISSING", (ref,), uncertain=ref not in required))
            if ref in required:
                violations.append(Violation("REQUIRED_CONFLICT", (ref,), reason="WINDOW_RULE_MISSING"))
            continue
        windows.append(work_window(ref, resolved, rule))

    anchors = list(windows)
    for commitment in sorted(plan.fixed, key=lambda item: (item.start, item.id)):
        index = next((i for i, anchor in enumerate(anchors) if _begin(anchor) > commitment.start), len(anchors))
        anchors.insert(index, commitment)
    previous = None
    for anchor in anchors:
        if _begin(anchor) < plan.available_from or _end(anchor) > plan.available_until:
            violations.append(_conflict(anchor, "OUTSIDE_AVAILABILITY"))
        if previous is not None and _end(previous) > _begin(anchor):
            violations.append(_conflict(anchor, "OVERLAP"))
            refs = tuple(item.ref for item in (previous, anchor)
                         if isinstance(item, WorkWindow) and item.ref in required)
            if refs:
                violations.append(Violation("REQUIRED_CONFLICT", refs, reason="OVERLAP"))
        previous = anchor
    windows = tuple(windows)

    def failure(items):
        items = tuple(dict.fromkeys(items))
        return Validation("indeterminate" if all(item.uncertain for item in items) else "infeasible",
                          windows=windows, violations=items, fixed_commitments=plan.fixed)

    if violations:
        return failure(violations)

    initial = plan.prior or State(plan.origin, plan.available_from, plan.trip_zone)
    frontier = (initial,)
    for anchor in anchors:
        successors, blocked = {}, []
        key = anchor.id if isinstance(anchor, FixedCommitment) else anchor.ref
        for state in frontier:
            outcome = advance(state, anchor, road_estimates, plan.policy, network_version=snapshot.network_version,
                              as_of=snapshot.road_as_of or snapshot.as_of, departure=plan.departure_by_anchor.get(key))
            blocked.extend(outcome.violations)
            for successor in outcome.states:
                value = _resource_key(successor)
                if value not in successors or state_order(successor) < state_order(successors[value]):
                    successors[value] = successor
        if not successors:
            if isinstance(anchor, WorkWindow) and anchor.ref in required and any(not item.uncertain for item in blocked):
                blocked.append(Violation("REQUIRED_CONFLICT", (anchor.ref,), reason=blocked[0].code))
            return failure(blocked)
        frontier = tuple(successors.values())
    return _finish(min(frontier, key=state_order), plan, windows)
