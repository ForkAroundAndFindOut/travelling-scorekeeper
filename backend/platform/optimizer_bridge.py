"""Compose W2 catalog, W4 roads, W5 validation, and W7 finance for W8."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import Field

from backend.catalog.reader import CatalogReader
from backend.catalog.wire import event_model, venue_model
from backend.finance import models as money
from backend.finance.assessment import assess_finances
from backend.finance.pricing import FINANCE_VERSION, PROJECTED_WORK
from backend.finance.repository import FinanceNotFound, FrozenFinance
from backend.finance.v1 import IntervalPricingDetails, segments_from_validation, to_v1_ledger
from backend.optimization import models as opt
from backend.optimization.jobs import OptimizationJobs, Queue, create_job_handler
from backend.optimization.ports import Anchor, Transition
from backend.optimization.snapshot import InputsExpired, arrival_after, departure_for
from backend.optimization.wire import (
    from_route_point, from_wire_ledger, from_wire_road, from_wire_validation, to_plan_input, to_route_point,
)
from backend.planning.timeline.allocate import State
from backend.planning.timeline.policy import Policy
from backend.planning.validation import validator
from backend.planning.validation.wire import read_event, read_fixed, read_plan, write_validation
from backend.planning.windows import eligibility
from backend.platform_queue.runner import JobFailure
from backend.routing.geometry.service import geometry_for_estimate
from backend.routing.matrix.models import Estimate, TravelPair
from backend.routing.matrix.service import TravelEstimator
from backend.routing.matrix.wire import read_estimate, read_point, write_estimate
from contracts.v1.catalog import SportsEvent, Venue
from contracts.v1.planning import FixedCommitment, RoadEstimate, RoutePoint, Validation as WireValidation


FinanceSource = Callable[[str, opt.SearchRequest, tuple[money.AssignmentRef, ...]], FrozenFinance]
WINDOW_RULES = {"football": eligibility.FOOTBALL, "basketball": eligibility.BASKETBALL}
CATALOG_REJECTIONS = {
    "missing_ref": ("unresolved", "EVENT_MISSING"),
    "cancelled": ("ineligible", "EVENT_CANCELLED"),
    "postponed": ("ineligible", "EVENT_POSTPONED"),
    "completed": ("ineligible", "EVENT_COMPLETED"),
    "in_progress": ("ineligible", "EVENT_IN_PROGRESS"),
    "unconfirmed_status": ("unresolved", "EVENT_STATUS_UNCONFIRMED"),
    "unconfirmed_time": ("unresolved", "TIME_UNCONFIRMED"),
    "unresolved_venue": ("unresolved", "LOCATION_UNVERIFIED"),
    "outside_search_scope": ("ineligible", "OUTSIDE_SEARCH_SCOPE"),
}


def _wire(value):
    return value.model_dump(mode="json", by_alias=True)


def _version(value):
    return hashlib.sha256(opt.Document.from_value(value).json_text.encode()).hexdigest()


def _invalid_request(message):
    return HTTPException(status_code=422, detail={"code": "INVALID_OPTIMIZATION_PLAN", "message": message})


def with_fixed_fares(finance: FrozenFinance, fixed: tuple[validator.FixedCommitment, ...]) -> FrozenFinance:
    """Use each expense identity once, including a missing fare for an unpriced fixed leg."""
    known_ids = {expense.expense_id for expense in finance.expenses}
    missing = []
    for leg in fixed:
        expense_id = leg.expense_ref or f"fixed-fare:{leg.id}"
        if expense_id not in known_ids:
            missing.append(money.Expense(expense_id, money.ExpenseKind.FARE, money.CostBasis.FORECAST,
                                         None, reason="fare_unknown", leg_id=f"fixed:{leg.id}"))
            known_ids.add(expense_id)
    return replace(finance, expenses=(*finance.expenses, *missing))


class CatalogCandidates:
    def __init__(self, catalog: CatalogReader, freeze_finance: FinanceSource, *,
                 network_version: str, clock: Callable[[], datetime], schedule_valid_for: timedelta | None = None):
        self.catalog = catalog
        self.freeze_finance = freeze_finance
        self.network_version = network_version
        self.clock = clock
        self.schedule_valid_for = schedule_valid_for

    def capture(self, principal_id, request, explicit_refs):
        as_of = eligibility.instant(self.clock().replace(microsecond=0))
        plan = request.plan
        try:
            wire_plan = to_plan_input(plan)
            domain = read_plan(wire_plan)
        except ValueError as exc:
            raise _invalid_request("Check the driving policy, timeline and fixed commitments.") from exc
        filters = wire_plan.filters
        for key in ("sportIds", "leagueIds", "seasonIds", "competitionIds", "teamIds"):
            if key in filters and (not isinstance(filters[key], list) or any(type(item) is not str for item in filters[key])):
                raise _invalid_request(f"Supply {key} as a list of identifiers.")
        if not filters.keys() & {"fromUtc", "untilUtc", "localDateFrom", "localDateThrough"}:
            zone = ZoneInfo(plan.planning_time_zone)
            filters = {**filters, "fromUtc": domain.available_from.isoformat(), "untilUtc": domain.available_until.isoformat(),
                       "localDateFrom": domain.available_from.astimezone(zone).date().isoformat(),
                       "localDateThrough": (domain.available_until - timedelta(seconds=1)).astimezone(zone).date().isoformat()}
        try:
            snapshot = self.catalog.candidate_snapshot(
                wire_plan.search_scope, filters, [_wire(ref) for ref in explicit_refs], as_of=as_of.isoformat(),
            )
        except (ValueError, TypeError, AttributeError) as exc:
            raise _invalid_request("Check the catalog filter dates and search bounds.") from exc
        refs = sorted({opt.Ref.model_validate(row["ref"]) for row in snapshot["candidates"]} | set(explicit_refs),
                      key=lambda ref: ref.key)
        try:
            finance = self.freeze_finance(principal_id, request, tuple(money.AssignmentRef(ref.event_id, ref.session_id)
                                                                       for ref in refs))
        except FinanceNotFound as exc:
            raise InputsExpired("The selected compensation profile is unavailable.") from exc
        if finance.finance_version != FINANCE_VERSION:
            raise InputsExpired("The selected finance inputs use an unsupported version.")
        if plan.profile_id is not None and finance.profile.profile_id != plan.profile_id:
            raise InputsExpired("The selected compensation profile is unavailable.")
        finance = with_fixed_fares(finance, domain.fixed)
        payload = finance.to_payload()
        states = {opt.Ref.model_validate(state["assignmentRef"]): state for state in payload["assignmentStates"]}

        candidates = tuple(self._candidate(row, states) for row in snapshot["candidates"])
        exclusions = tuple(self._excluded(row) for row in snapshot["excluded"])
        expenses = {"heads": payload["expenseRevisions"], "items": payload["expenses"]}
        versions = opt.Versions(
            schema_version="v1", catalog_version=snapshot["catalogVersion"],
            data_watermark=_version(snapshot["freshness"]), network_version=self.network_version,
            validator_version=validator.VALIDATOR_VERSION, finance_version=FINANCE_VERSION,
            profile_version=f"{finance.profile.profile_id}:{finance.profile.version}",
            assignment_version=_version({"heads": payload["assignmentRevisions"], "items": payload["assignmentStates"]}),
            expense_version=_version(expenses),
        )
        return opt.SnapshotInputs(as_of=as_of, versions=versions, candidates=candidates, exclusions=exclusions,
                                  profile=opt.Document.from_value(payload["profile"]),
                                  expenses=opt.Document.from_value(expenses))

    def _candidate(self, row, states):
        ref = opt.Ref.model_validate(row["ref"])
        event, venue = event_model(row["event"]), venue_model(row["venue"])
        slot = event if ref.session_id is None else next(item for item in event.sessions if item.id == ref.session_id)
        location = from_route_point(RoutePoint(id=venue.id, point=venue.routable_point or venue.point,
                                               coordinate_version=venue.coordinate_version))
        valid_until = event.verified_at + self.schedule_valid_for if self.schedule_valid_for is not None else None
        return opt.Candidate(ref=ref, event_revision=event.revision, start_utc=slot.start_utc, venue=location,
                             facts=opt.Document.from_value({"event": _wire(event), "venue": _wire(venue),
                                                            "validUntil": valid_until.isoformat() if valid_until else None}),
                             assignment_state=opt.Document.from_value(states.get(ref, {"assignmentRef": _wire(ref)})))

    @staticmethod
    def _excluded(row):
        _, code = CATALOG_REJECTIONS.get(row["reason"], ("unresolved", "CATALOG_UNRESOLVED"))
        return opt.Reason(code=code, message=code, refs=(opt.Ref.model_validate(row["ref"]),))


class DirectedRoads:
    def __init__(self, estimator: TravelEstimator, *, include_geometry: bool = False):
        self.estimator = estimator
        self.include_geometry = include_geometry

    def freeze(self, pairs, network_version):
        if self.estimator.provider.network_version != network_version:
            raise InputsExpired("The pinned road network is unavailable.")
        travel_pairs = tuple(TravelPair(read_point(to_route_point(origin)), read_point(to_route_point(destination)))
                             for origin, destination in pairs)
        roads = []
        estimates = self.estimator.estimate(travel_pairs, network_version)
        for (origin, destination), expected, estimate in zip(pairs, travel_pairs, estimates, strict=True):
            if estimate.pair != expected:
                raise ValueError("The road estimator returned different directed endpoints.")
            shape = geometry_for_estimate(self.estimator.provider, estimate).geojson if self.include_geometry else None
            geometry = tuple(opt.Point(longitude=x, latitude=y) for x, y in shape["coordinates"]) if shape else ()
            roads.append(from_wire_road(write_estimate(estimate), origin, destination, geometry=geometry))
        return tuple(roads)


def _facts(candidate):
    facts = candidate.facts.value()
    ref = eligibility.AssignmentRef(candidate.ref.event_id, candidate.ref.session_id)
    venue = Venue.model_validate(facts["venue"])
    event = SportsEvent.model_validate(facts["event"])
    expiry = facts.get("validUntil")
    return read_event(ref, event, {venue.id: venue}, valid_until=datetime.fromisoformat(expiry) if expiry else None)


def _status(candidate):
    return candidate.assignment_state.value().get("status", "unassessed") if candidate else "unassessed"


def _reason(violation):
    return opt.Reason(code=violation.code, message=violation.reason or violation.code,
                      refs=tuple(opt.Ref(event_id=ref.event_id, session_id=ref.session_id) for ref in violation.refs),
                      fixed_ids=(violation.commitment_id,) if violation.commitment_id else ())


@dataclass(frozen=True)
class FeasibilityState:
    state: State
    policy: Policy


class PricedValidation(opt.Validation):
    finance_timeline: tuple[money.Segment, ...] = Field(exclude=True)


class SharedFeasibility:
    def evaluate(self, ref, candidate, plan, inputs):
        key = eligibility.AssignmentRef(ref.event_id, ref.session_id)
        facts = _facts(candidate) if candidate else None
        resolved = eligibility.evaluate(key, facts, _status(candidate), inputs.as_of)
        if candidate is None:
            rejected = tuple(reason for reason in inputs.exclusions if ref in reason.refs)
            if rejected:
                ineligible = {code for status, code in CATALOG_REJECTIONS.values() if status == "ineligible"}
                status = "ineligible" if any(reason.code in ineligible for reason in rejected) else "unresolved"
                return opt.Eligibility(status=status, reasons=rejected)
        reasons = resolved.reasons
        status = resolved.status
        if status == "eligible":
            rule = WINDOW_RULES.get(facts.sport)
            if rule is None and resolved.end is None:
                status, reasons = "unresolved", ("WINDOW_RULE_MISSING",)
            else:
                window = eligibility.work_window(key, resolved, rule)
                if window.arrival < plan.available_from_utc or window.release > plan.available_until_utc:
                    status, reasons = "ineligible", ("OUTSIDE_AVAILABILITY",)
        return opt.Eligibility(status=status, reasons=tuple(opt.Reason(code=code, message=code, refs=(ref,))
                                                            for code in reasons))

    def initial(self, manifest):
        plan = read_plan(to_plan_input(manifest.request.plan))
        return FeasibilityState(State(plan.origin, plan.available_from, plan.trip_zone), plan.policy)

    def advance(self, current, anchor, road, manifest):
        inputs = manifest.inputs
        if isinstance(anchor, opt.FixedCommitment):
            next_anchor = read_fixed(FixedCommitment.model_validate(anchor.commitment.value()))
        else:
            facts = _facts(anchor)
            resolved = eligibility.evaluate(facts.ref, facts, _status(anchor), inputs.as_of)
            next_anchor = eligibility.work_window(facts.ref, resolved, WINDOW_RULES.get(facts.sport))
        destination = read_point(to_route_point(departure_for(anchor)))
        pair = TravelPair(current.state.location, destination)
        estimate = _read_road(road)
        outcome = validator.advance(current.state, next_anchor, {pair: estimate} if estimate else {}, current.policy,
                                    network_version=inputs.versions.network_version, as_of=inputs.as_of)
        return Transition(tuple(FeasibilityState(state, current.policy) for state in outcome.states),
                          tuple(_reason(item) for item in outcome.violations),
                          any(item.uncertain for item in outcome.violations))

    def validate(self, anchors: tuple[Anchor, ...], manifest: opt.Manifest) -> opt.Validation:
        inputs = manifest.inputs
        refs = tuple(anchor.ref for anchor in anchors if isinstance(anchor, opt.Candidate))
        plan = read_plan(to_plan_input(manifest.request.plan, refs))
        events, states, revisions = {}, {}, {}
        for anchor in anchors:
            if isinstance(anchor, opt.Candidate):
                facts = _facts(anchor)
                events[facts.ref] = facts
                states[facts.ref] = _status(anchor)
                revisions[facts.ref] = str(anchor.event_revision)
        snapshot = validator.Snapshot(inputs.as_of, inputs.versions.network_version, events, states,
                                      expected_revisions=revisions)
        roads = {}
        origin = manifest.request.plan.origin
        selected = set()
        for anchor in anchors:
            destination = departure_for(anchor)
            selected.add((origin.key, destination.key))
            origin = arrival_after(anchor)
        for road in manifest.roads:
            if (road.from_key, road.to_key) in selected and (edge := _read_road(road)) is not None:
                roads[edge.pair] = edge
        result = validator.validate(plan, snapshot, roads)
        wire = write_validation(result)
        assessed = from_wire_validation(wire, drive_seconds=result.metrics.get("driveSeconds", 0),
                                        distance_meters=result.metrics.get("distanceMeters", 0),
                                        connection_slack_seconds=result.slack_seconds)
        return PricedValidation(**assessed.model_dump(exclude={"reasons"}),
                                finance_timeline=_pricing_segments(result, wire, manifest.request.plan.planning_time_zone),
                                reasons=tuple(_reason(item) for item in result.violations))


def _read_road(road: opt.Road) -> Estimate | None:
    return read_estimate(RoadEstimate.model_validate(road.estimate.value())) if road.estimate.json_text != "{}" else None


def _pricing_segments(result: validator.Validation, wire: WireValidation, planning_time_zone: str):
    details = {}
    zone = ZoneInfo(planning_time_zone)
    per_diem_days = set()
    for index, item in enumerate(result.timeline):
        if item.kind not in {"wait", "rest"}:
            day = item.start.astimezone(zone).date()
            last_day = (item.end - timedelta(seconds=1)).astimezone(zone).date()
            while day <= last_day:
                per_diem_days.add(day.isoformat())
                day += timedelta(days=1)
        details[index] = IntervalPricingDetails(
            work_phase=money.SegmentKind(item.work_phase) if item.work_phase else None, leg_id=item.leg_id,
            time_billable=item.billable if item.kind == "transit" else None,
            mileage_billable=item.source != "manual_duration",
        )
    segments = segments_from_validation(wire, details)
    # W7 deduplicates per diem days. A zero-duration marker adds no committed or billable time.
    return (*segments, *(money.Segment(money.SegmentKind.WAIT, 0, per_diem_day=day) for day in sorted(per_diem_days)))


def price_validated(result: validator.Validation, finance: FrozenFinance, *, planning_time_zone: str) -> money.Ledger:
    segments = _pricing_segments(result, write_validation(result), planning_time_zone)
    return assess_finances(segments, with_fixed_fares(finance, result.fixed_commitments), result.status).ledger


class SharedPricing:
    def price(self, validation, anchors, manifest):
        finances = manifest.inputs
        expenses = finances.expenses.value()
        terms = FrozenFinance.from_payload({
            "profile": finances.profile.value(), "financeVersion": finances.versions.finance_version,
            "assignmentStates": [anchor.assignment_state.value() for anchor in anchors if isinstance(anchor, opt.Candidate)],
            "assignmentRevisions": [], "expenses": expenses["items"], "expenseRevisions": expenses["heads"],
        })
        ledger = assess_finances(validation.finance_timeline, terms, validation.status).ledger
        projected = sum(state.status in PROJECTED_WORK for state in terms.assignment_states)
        confirmed = sum(state.status == money.AssignmentStatus.CONFIRMED for state in terms.assignment_states)
        return from_wire_ledger(to_v1_ledger(ledger), unpaid_driving_seconds=ledger.unpaid_driving_seconds,
                                confirmed_assignments=confirmed, projected_assignments=projected, projected=bool(projected))


def _supports(versions: opt.Versions) -> bool:
    return (versions.schema_version, versions.validator_version, versions.finance_version) == (
        "v1", validator.VALIDATOR_VERSION, FINANCE_VERSION,
    )


def build_optimizer_handler(*, supports_inputs: Callable[[opt.Versions], bool] = lambda _: True):
    handler = create_job_handler(SharedFeasibility(), SharedPricing(),
                                 lambda versions: _supports(versions) and supports_inputs(versions))

    def run(lease):
        try:
            return handler(lease)
        except InputsExpired as exc:
            raise JobFailure(exc.code, retryable=False) from exc

    return run


def build_optimizer(queue: Queue, catalog: CatalogReader, estimator: TravelEstimator, *, network_version: str,
                    clock: Callable[[], datetime], freeze_finance: FinanceSource, include_geometry: bool = False,
                    schedule_valid_for: timedelta | None = None,
                    supports_inputs: Callable[[opt.Versions], bool] = lambda _: True):
    candidates = CatalogCandidates(catalog, freeze_finance, network_version=network_version, clock=clock,
                                   schedule_valid_for=schedule_valid_for)
    roads = DirectedRoads(estimator, include_geometry=include_geometry)
    return OptimizationJobs(queue, candidates, roads, SharedFeasibility()), build_optimizer_handler(supports_inputs=supports_inputs)
