"""Entirely synthetic contract vectors. These fakes never call a provider."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from contracts.v1 import planning as wire

from backend.optimization.models import (
    Candidate, Document, Eligibility, Limits, Location, Plan, Point,
    Reason, Ref, SearchRequest, SnapshotInputs, Validation, Versions, FixedCommitment,
)
from backend.optimization.ports import Transition
from backend.optimization.snapshot import arrival_after, departure_for, freeze_roads, normalize_inputs, prepare
from backend.optimization.wire import from_wire_ledger, from_wire_road, from_wire_validation, to_route_point


START = datetime(2026, 12, 5, tzinfo=timezone.utc)
VERSIONS = Versions(schema_version="v1", catalog_version="synthetic-catalog-1",
                    data_watermark="synthetic-watermark-1", network_version="synthetic-roads-1",
                    validator_version="synthetic-validator-1", finance_version="synthetic-finance-1",
                    profile_version="synthetic-profile-1", assignment_version="synthetic-states-1",
                    expense_version="synthetic-expenses-1")


def at(seconds):
    return START + timedelta(seconds=seconds)


def place(name, lat, lon):
    return Location(id=name, coordinate_version=1, point=Point(latitude=lat, longitude=lon))


def event(name, t, venue, pay=22_500, *, status="scheduled", session_id=None, parking_line=None):
    return Candidate(ref=Ref(event_id=name, session_id=session_id), start_utc=at(t), venue=venue,
                     event_revision=1, terminal_region=venue.id,
                     facts=Document.from_value({"status": status, "duration": 3_600, "payCents": pay,
                                                "parkingLine": parking_line}))


HOME = place("synthetic-home", 35.768, -78.665)
A = event("anchor", 5_400, place("Central", 35.800, -78.630))
E1 = event("east-first", 14_400, place("East mid", 35.760, -77.890), 23_000)
E2 = event("east-final", 25_200, place("East", 35.609, -77.368), 25_000, parking_line="east-parking")
T1 = event("triangle-first", 14_400, place("Triangle mid", 35.996, -78.898), 22_000)
T2 = event("triangle-final", 25_200, place("Triangle", 35.901, -79.049), 23_000)
W1 = event("west-first", 14_400, place("West mid", 36.073, -79.791), 23_800)
W2 = event("west-final", 25_200, place("West", 36.101, -80.256), 25_500)
END = event("shared-final", 40_000, place("Shared endpoint", 36.590, -78.605), 26_000)
POSTPONED = event("postponed", 27_000, W2.venue, status="postponed")
EXCLUDED = event("never-select", 32_400, E2.venue, 100_000)


def _roads():
    return {
        (HOME.id, A.venue.id): 1_200,
        (A.venue.id, E1.venue.id): 2_000,
        (A.venue.id, E2.venue.id): 3_000,
        (A.venue.id, T1.venue.id): 800,
        (A.venue.id, T2.venue.id): 1_300,
        (A.venue.id, W1.venue.id): 2_500,
        (A.venue.id, W2.venue.id): 3_500,
        (E1.venue.id, E2.venue.id): 1_900,
        (T1.venue.id, T2.venue.id): 950,
        (W1.venue.id, W2.venue.id): 5_000,
        (E2.venue.id, END.venue.id): 3_000,
        (T2.venue.id, END.venue.id): 3_000,
        (W2.venue.id, END.venue.id): 3_000,
    }


class SyntheticRoads:
    def __init__(self, values=None, unavailable=()):
        self.values = _roads() if values is None else values
        self.unavailable = set(unavailable)
        self.cache = {}
        self.attempts = []
        self.cache_hits = 0

    def freeze(self, pairs, network_version):
        roads = []
        for origin, target in pairs:
            key = (network_version, origin.key, target.key)
            if key in self.cache:
                self.cache_hits += 1
                roads.append(self.cache[key])
                continue
            self.attempts.append(key)
            pair = (origin.id, target.id)
            duration = 0 if origin.key == target.key else self.values.get(pair)
            unavailable = pair in self.unavailable
            if unavailable:
                duration = None
            status = "unavailable" if unavailable else ("ok" if duration is not None else "no_route")
            estimate = wire.RoadEstimate(
                pair=wire.TravelPair(origin=to_route_point(origin), destination=to_route_point(target)),
                network_version=network_version, status=status, duration_seconds=duration,
                distance_meters=duration * 18 if duration is not None else None,
                source="synthetic-directed-road", calculated_at=START,
            )
            road = from_wire_road(estimate, origin, target, geometry=(origin.point, target.point) if duration else ())
            if not unavailable:
                self.cache[key] = road
            roads.append(road)
        return tuple(roads)


@dataclass(frozen=True)
class State:
    location: Location
    available_seconds: int
    driving_seconds: int = 0


class SyntheticFeasibility:
    """A fixture-only authority modeling buffered legs, work and a fixed transfer."""

    version = "synthetic-validator-1"

    def __init__(self):
        self.evaluated = []
        self.validated = []

    def evaluate(self, ref, candidate, plan, inputs):
        self.evaluated.append(ref)
        if candidate is None:
            return Eligibility(status="unresolved", reasons=(Reason(code="MISSING_ASSIGNMENT", message="Missing.",
                                                                     refs=(ref,)),))
        if candidate.facts.value()["status"] == "postponed":
            return Eligibility(status="ineligible", reasons=(Reason(code="EVENT_POSTPONED", message="Postponed.",
                                                                     refs=(ref,)),))
        return Eligibility(status="eligible")

    def initial(self, manifest):
        return State(manifest.request.plan.origin, 0)

    def _move(self, state, anchor, road, manifest):
        if not road or road.status != "ok":
            code = "ROAD_UNAVAILABLE" if not road or road.status == "unavailable" else "NO_DIRECTED_ROAD"
            return None, None, Reason(code=code, message="Directed road unavailable.")
        assert (road.from_key, road.to_key) == (state.location.key, departure_for(anchor).key)
        start = int((anchor.start_utc - START).total_seconds())
        duration = anchor.commitment.value()["duration"] if isinstance(anchor, FixedCommitment) else anchor.facts.value()["duration"]
        slack = start - state.available_seconds - road.duration_seconds - (900 if road.duration_seconds else 0)
        drive = state.driving_seconds + road.duration_seconds
        if slack < 0 or start + duration > int((manifest.request.plan.available_until_utc - START).total_seconds()):
            return None, slack, Reason(code="MISSED_BUFFERED_ARRIVAL", message="Missed required arrival.")
        if drive > manifest.request.plan.policy.value()["maxDailyDriveHours"] * 3_600:
            return None, slack, Reason(code="MAX_DAILY_DRIVING", message="Daily driving limit exceeded.")
        return State(arrival_after(anchor), start + duration, drive), slack, None

    def advance(self, state, anchor, road, manifest):
        result, _, error = self._move(state, anchor, road, manifest)
        return Transition(successors=(result,) if result else (), reasons=(error,) if error else (),
                          indeterminate=bool(error and error.code == "ROAD_UNAVAILABLE"))

    def validate(self, anchors, manifest):
        self.validated.append(tuple(anchor.id if isinstance(anchor, FixedCommitment) else anchor.ref
                                    for anchor in anchors))
        state = self.initial(manifest)
        roads = {(road.from_key, road.to_key): road for road in manifest.roads}
        total_distance = 0
        slacks = []
        estimates = []
        timeline = []
        work_windows = []
        for anchor in anchors:
            road = roads.get((state.location.key, departure_for(anchor).key))
            state, slack, error = self._move(state, anchor, road, manifest)
            if error:
                return Validation(status="indeterminate" if error.code == "ROAD_UNAVAILABLE" else "infeasible",
                                  reasons=(error,))
            total_distance += road.distance_meters
            slacks.append(slack)
            estimates.append(wire.RoadEstimate.model_validate(road.estimate.value()))
            fixed = isinstance(anchor, FixedCommitment)
            ref = None if fixed else wire.AssignmentRef.model_validate(anchor.ref.model_dump())
            work_windows.extend(() if fixed else (wire.TimeWindow(from_utc=anchor.start_utc,
                                                                  until_utc=at(state.available_seconds)),))
            timeline.append(wire.TimelineInterval(start_utc=anchor.start_utc, end_utc=at(state.available_seconds),
                                                  kind="transit" if fixed else "work", display_zone="America/New_York",
                                                  provenance="synthetic-validator", ref=ref, billable=not fixed))
        result = wire.Validation(status="feasible", validator_version=self.version, timeline=timeline,
                                 leg_estimates=estimates, assignment_windows=work_windows,
                                 minimum_slack_seconds=min(slacks, default=None),
                                 metrics={"driveSeconds": state.driving_seconds}, violations=[], warnings=[])
        return from_wire_validation(result, drive_seconds=state.driving_seconds, distance_meters=total_distance,
                                    connection_slack_seconds=tuple(slacks))


class SyntheticPricing:
    def __init__(self):
        self.priced = []

    def price(self, validation, anchors, manifest):
        assert validation.status == "feasible"
        self.priced.append(anchors)
        expenses = manifest.inputs.expenses.value()
        gross = costs = 0
        missing = []
        for anchor in anchors:
            if isinstance(anchor, FixedCommitment):
                costs += anchor.commitment.value()["fareCents"]
                continue
            data = anchor.facts.value()
            gross += data["payCents"]
            line = data["parkingLine"]
            if line:
                if line not in expenses:
                    missing.append(wire.MissingLine(expense_line_id=line, kind="parking", reason="estimate needed",
                                                   ref=wire.AssignmentRef.model_validate(anchor.ref.model_dump())))
                else:
                    costs += expenses[line]
        projected_assignments = sum(isinstance(anchor, Candidate) for anchor in anchors)
        billable = 3_600 * projected_assignments
        ledger = wire.Ledger(
            finance_version="synthetic-finance-1", status="incomplete" if missing else ("estimated" if costs else "known"),
            work_pay_cents=gross, travel_pay_cents=0, reimbursement_cents=0, gross_cents=gross, operating_cost_cents=0,
            known_expense_cents=costs, net_cents=None if missing else gross - costs,
            billable_seconds=billable, committed_seconds=billable, net_per_committed_hour_cents=None,
            lines=[], missing_lines=missing, assumptions=["All assignments are synthetic and projected."],
        )
        return from_wire_ledger(ledger, unpaid_driving_seconds=0, confirmed_assignments=0,
                               projected_assignments=projected_assignments, projected=True)


def vector(*, candidates=(A, E1, E2, T1, T2, W1, W2, EXCLUDED, POSTPONED), required=(A.ref,),
           preferred=(E2.ref,), excluded=(EXCLUDED.ref,), final=None, fixed=(), **limit_changes):
    plan = Plan(origin=HOME, available_from_utc=START, available_until_utc=at(60_000),
                planning_time_zone="America/New_York", search_scope=Document.from_value({"mode": "reachable"}),
                policy=Document.from_value({"maxDailyDriveHours": 12, "minimumRestHours": 8}),
                required_refs=required, preferred_refs=preferred, excluded_refs=excluded, final_ref=final, fixed=fixed)
    request = SearchRequest(plan=plan, limits=Limits(**limit_changes))
    inputs = SnapshotInputs(as_of=START, versions=VERSIONS, candidates=candidates,
                            profile=Document.from_value({"synthetic": True}),
                            expenses=Document.from_value({"east-parking": 500}))
    return request, normalize_inputs(inputs)


def frozen(request, inputs, roads=None, feasibility=None):
    feasibility = feasibility or SyntheticFeasibility()
    return freeze_roads(request, inputs, prepare(request, inputs, feasibility), roads or SyntheticRoads())
