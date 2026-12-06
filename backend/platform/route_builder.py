"""Preview the selected games with the same driving and work rules as saved routes."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, model_validator

from backend.itineraries.repository import Transaction
from backend.planning.validation.validator import validate
from backend.planning.validation.wire import write_ref
from backend.routing.matrix.models import TravelPair
from contracts.v1.common import AssignmentRef, Id, TimeWindow, TimeZone, WireModel
from contracts.v1.planning import PlanInput, Policy, RoutePoint, SelectionSet


class PreviewInput(WireModel):
    origin: RoutePoint
    origin_time_zone: TimeZone
    availability: TimeWindow
    planning_time_zone: TimeZone
    policy: Policy = Field(default_factory=Policy)
    ordered_refs: list[AssignmentRef] = Field(min_length=1, max_length=100)
    profile_id: Id = "default"

    @model_validator(mode="after")
    def unique_stops(self):
        if len(self.ordered_refs) != len({ref.key() for ref in self.ordered_refs}):
            raise ValueError("A game or session can only appear once in the route.")
        return self

    def plan(self):
        return PlanInput(**self.model_dump(), filters={}, search_scope={}, fixed_commitments=[],
                         selections=SelectionSet(required=[], preferred=[], excluded=[], final_ref=None),
                         action="generate")


class PreviewRequest(WireModel):
    input: PreviewInput
    optimize: bool


MESSAGES = {
    "OVERLAP": "This stop overlaps the previous game's work window.",
    "TRAVEL_GAP": "There is too little time to drive here before its required arrival.",
    "OUTSIDE_AVAILABILITY": "The game's work window extends outside your availability.",
    "TRAVEL_UNKNOWN": "A drive time for this connection is unavailable.",
    "OUT_OF_COVERAGE": "This connection is outside the current driving network.",
    "UNROUTABLE": "No drivable connection is available between these stops.",
    "NO_ROUTE": "No drivable connection is available between these stops.",
    "DAILY_DRIVE_LIMIT": "This connection exceeds the daily driving limit.",
    "REST_LIMIT": "This connection needs more time for breaks or rest.",
    "TIME_UNCONFIRMED": "The game's start time is unconfirmed.",
    "LOCATION_UNVERIFIED": "The game needs a verified venue before it can be routed.",
    "EVENT_STALE": "The game needs a fresh schedule confirmation.",
    "EVENT_NOT_YET_KNOWN": "The game was unavailable at the planning time.",
    "EVENT_STATUS_UNCONFIRMED": "The game's schedule status is unconfirmed.",
    "EVENT_CONDITIONAL": "The game is listed as conditional.",
    "EVENT_CANCELLED": "The game has been canceled.",
    "EVENT_POSTPONED": "The game has been postponed.",
    "EVENT_COMPLETED": "The game has already finished.",
    "EVENT_IN_PROGRESS": "The game is in progress.",
    "EVENT_IN_PAST": "The game's start is already past.",
    "EVENT_MISSING": "This game or session is no longer in the schedule.",
    "ASSIGNMENT_UNAVAILABLE": "This assignment is marked unavailable.",
    "ASSIGNMENT_COMPLETED": "This assignment is marked completed.",
    "WINDOW_RULE_MISSING": "There is no confirmed end time or work duration for this game.",
}
CONNECTION_CODES = {
    "OVERLAP", "TRAVEL_GAP", "TRAVEL_UNKNOWN", "OUT_OF_COVERAGE", "UNROUTABLE",
    "NO_ROUTE", "UNREACHABLE", "DAILY_DRIVE_LIMIT", "REST_LIMIT",
}


def _ref(ref):
    return write_ref(ref).model_dump(mode="json", by_alias=True) if ref else None


def _legs(plan, snapshot):
    locations = [plan.origin, *(fact.point if (fact := snapshot.events.get(ref)) else None
                                for ref in plan.ordered)]
    return [TravelPair(left, right) if left is not None and right is not None else None
            for left, right in zip(locations, locations[1:])]


def preview(plan, snapshot, estimator, *, optimize):
    if optimize:
        # Each assignment occupies a positive-duration, fixed UTC work window.
        # Any other order would overlap, so chronological order is the only
        # potentially feasible complete order and necessarily minimizes driving.
        windows = {window.ref: window for window in validate(plan, snapshot, {}).windows}
        unknown = datetime.max.replace(tzinfo=timezone.utc)
        plan = replace(plan, ordered=tuple(sorted(
            plan.ordered, key=lambda ref: windows[ref].arrival if ref in windows else unknown,
        )))

    pairs = _legs(plan, snapshot)
    unique = tuple(dict.fromkeys(pair for pair in pairs if pair is not None))
    estimates = {edge.pair: edge for edge in estimator.estimate(unique, snapshot.network_version)}
    result = validate(plan, snapshot, estimates)
    windows = {window.ref: window for window in result.windows}
    feasible = result.status == "feasible"
    stops, conflicts = [], {}
    previous = dict(zip(plan.ordered, (None, *plan.ordered)))

    def conflict(ref, code, *, late=None):
        key = (ref, code)
        if key not in conflicts or late is not None:
            conflicts[key] = {
                "ref": _ref(ref), "fromRef": _ref(previous.get(ref)) if code in CONNECTION_CODES else None,
                "code": code, "message": MESSAGES.get(code, "The driving rules could not confirm this stop."),
                "lateSeconds": late,
            }

    for violation in result.violations:
        for ref in violation.refs or (None,):
            conflict(ref, violation.code)

    release = plan.available_from
    proven_late = False
    for index, (ref, pair) in enumerate(zip(plan.ordered, pairs, strict=True)):
        window = windows.get(ref)
        edge = estimates.get(pair)
        drive = edge.base_seconds if edge and edge.status == "ok" else None
        arrival = None
        if feasible:
            drive = result.road_legs[index].base_seconds
            arrival = window.arrival - timedelta(seconds=result.slack_seconds[index])
        elif window:
            upstream = windows.get(previous[ref])
            if release is not None and drive is not None:
                breaks = max(0, (drive - 1) // plan.policy.continuous_drive_seconds)
                arrival = release + timedelta(seconds=drive + plan.policy.contingency(drive)
                                              + breaks * plan.policy.break_seconds)
                late = (arrival - window.arrival).total_seconds()
                if late > 0:
                    proven_late = True
                    conflict(ref, "OVERLAP" if upstream and upstream.release > window.arrival else "TRAVEL_GAP",
                             late=int(late))
            elif edge and edge.status != "ok":
                conflict(ref, "TRAVEL_UNKNOWN" if edge.status == "unavailable" else edge.status.upper())
            release = max(window.release, arrival + (window.release - window.arrival)) if arrival else window.release
        else:
            release = None
        stops.append({"ref": _ref(ref), "arrivalUtc": arrival, "driveSeconds": drive})

    durations = [stop["driveSeconds"] for stop in stops]
    return {
        "orderedRefs": [_ref(ref) for ref in plan.ordered], "status": "infeasible" if proven_late else result.status,
        "optimal": optimize and feasible, "driveSeconds": sum(durations) if None not in durations else None,
        "finishUtc": result.timeline[-1].end if feasible and result.timeline else None,
        "stops": stops, "conflicts": list(conflicts.values()),
    }


def create_router(engine, assessor):
    router = APIRouter()

    @router.post("/route-builder/preview")
    def route_preview(payload: PreviewRequest, request: Request):
        plan = payload.input.plan()
        with engine.connect() as connection:
            frozen = assessor.freeze(Transaction.platform(connection), request.state.principal_id,
                                     {"plan": plan.model_dump(mode="json", by_alias=True)})
        try:
            domain, snapshot, *_ = assessor.validation_inputs(plan, frozen)
        except ValueError as error:
            raise HTTPException(422, detail={"code": "INVALID_ROUTE_POLICY",
                                            "message": "Check the route availability and driving settings."}) from error
        return preview(domain, snapshot, assessor.estimator, optimize=payload.optimize)

    return router
