"""Preview the selected games with the same driving and work rules as saved routes."""

from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, model_validator

from backend.finance.v1 import to_v1_ledger
from backend.itineraries.repository import Transaction
from backend.planning.validation.validator import validate
from backend.planning.validation.wire import write_ref, write_validation
from backend.routing.matrix.models import TravelPair
from backend.routing.matrix.wire import write_point
from contracts.v1.catalog import Venue
from contracts.v1.common import AssignmentRef, Id, TimeWindow, TimeZone, WireModel
from contracts.v1.planning import PlanInput, Policy, RoutePoint, SelectionSet

from .itinerary_assessor import wire
from .optimizer_bridge import price_validated


class PreviewInput(WireModel):
    origin: RoutePoint | None = None
    origin_time_zone: TimeZone
    availability: TimeWindow
    planning_time_zone: TimeZone
    policy: Policy = Field(default_factory=Policy)
    ordered_refs: list[AssignmentRef] = Field(min_length=1)
    profile_id: Id = "default"

    @model_validator(mode="after")
    def unique_stops(self):
        if len(self.ordered_refs) != len({ref.key() for ref in self.ordered_refs}):
            raise ValueError("A game or session can only appear once in the route.")
        return self

    def plan(self, origin):
        return PlanInput(**{**self.model_dump(), "origin": origin}, filters={}, search_scope={}, fixed_commitments=[],
                         selections=SelectionSet(required=[], preferred=[], excluded=[], final_ref=None),
                         action="generate")


class PreviewRequest(WireModel):
    input: PreviewInput
    optimize: bool
    start_at_first_game: bool = False
    include_report: bool = False
    origin_name: str | None = Field(default=None, max_length=120)
    game_dates: tuple[date, date] | None = None

    @model_validator(mode="after")
    def valid_game_dates(self):
        if self.game_dates and (self.game_dates[0] > self.game_dates[1] or self.game_dates[1] == date.max):
            raise ValueError("Invalid game date range")
        return self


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


def _venue_for(ref, events, venues):
    event = events.get(ref.event_id)
    if not event:
        return None, None
    venue_id = event.venue_id
    if ref.session_id:
        session = next((item for item in event.sessions if item.id == ref.session_id), None)
        if session and session.venue_id:
            venue_id = session.venue_id
    return event, venues.get(venue_id)


def _built_report(plan, validated, stops, estimator, report_context, *, start_at_first_game, origin_name):
    events, venues, finances = report_context
    ledger = to_v1_ledger(price_validated(validated, finances, planning_time_zone=plan.trip_zone))
    journeys = {}
    for interval in validated.timeline:
        if interval.kind == "drive" and interval.leg_id:
            journeys.setdefault(interval.leg_id, interval.start)
    itinerary, map_stops, map_legs = [], [], []
    start_name = origin_name or "Starting point"
    previous_name = start_name
    for index, (ref, stop, window, edge) in enumerate(zip(
            plan.ordered, stops, validated.windows, validated.road_legs, strict=True)):
        event, venue = _venue_for(ref, events, venues)
        game = event.name if event else ref.event_id
        venue_name = venue.name if venue else None
        name = venue_name or game
        if index == 0 and start_at_first_game:
            start_name = name
        departure = journeys.get(f"road:{index + 2}", window.release)
        itinerary.append({
            **stop, "game": game, "venue": venue_name, "timeZone": window.zone,
            "arrivalUtc": window.arrival if edge.base_seconds == 0 else stop["arrivalUtc"],
            "reportUtc": window.arrival, "gameStartUtc": window.start,
            "releaseUtc": window.release, "departureUtc": departure, "distanceMeters": edge.base_meters,
        })
        map_stops.append({"ref": _ref(ref), "name": name, "point": write_point(window.point).point.model_dump()})
        if edge.base_meters:
            line = estimator.geometry_for_estimate(edge)
            map_legs.append({"name": f"{previous_name} → {name}", "stopIndex": index,
                             "networkVersion": edge.network_version,
                             "geometry": {"type": "Feature", "geometry": line.geojson, "properties": {}}
                             if line.geojson is not None and line.status == "ok" else None})
        previous_name = name
    return {
        "map": {"resultId": str(validated.timeline[-1].end) if validated.timeline else "built-route",
                "origin": write_point(plan.origin).point.model_dump(), "networkVersion": validated.road_legs[0].network_version,
                "stops": map_stops, "legs": map_legs},
        "stops": itinerary, "timeline": [wire(item) for item in write_validation(validated).timeline],
        "ledger": wire(ledger), "distanceMeters": validated.metrics["distanceMeters"],
        "planningTimeZone": plan.trip_zone, "startName": start_name, "restSeconds": plan.policy.rest,
    }


def preview(plan, snapshot, estimator, *, optimize, start_at_first_game=False, report_context=None,
            origin_name=None, game_dates=None):
    if optimize:
        # Each assignment occupies a positive-duration, fixed UTC work window.
        # Any other order would overlap, so chronological order is the only
        # potentially feasible complete order and necessarily minimizes driving.
        windows = {window.ref: window for window in validate(plan, snapshot, {}).windows}
        unknown = datetime.max.replace(tzinfo=timezone.utc)
        plan = replace(plan, ordered=tuple(sorted(
            plan.ordered, key=lambda ref: windows[ref].arrival if ref in windows else unknown,
        )))

    if start_at_first_game:
        first = snapshot.events.get(plan.ordered[0])
        if not first or first.point is None or not first.zone:
            refs = [_ref(ref) for ref in plan.ordered]
            return {"orderedRefs": refs, "status": "indeterminate", "optimal": False, "driveSeconds": None,
                    "finishUtc": None, "stops": [], "effectiveOrigin": None, "effectiveZone": None, "report": None,
                    "conflicts": [{"ref": refs[0], "fromRef": None, "code": "FIRST_VENUE_REQUIRED",
                                   "message": "The first game needs a mapped venue and time zone.", "lateSeconds": None}]}
        plan = replace(plan, origin=first.point, trip_zone=first.zone)
        if game_dates:
            zone = ZoneInfo(first.zone)
            plan = replace(plan, available_from=datetime.combine(game_dates[0], time.min, zone),
                           available_until=datetime.combine(game_dates[1] + timedelta(days=1), time.min, zone))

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
        "effectiveOrigin": wire(write_point(plan.origin)), "effectiveZone": plan.trip_zone,
        "effectiveAvailability": wire(TimeWindow(from_utc=plan.available_from.astimezone(timezone.utc),
                                                  until_utc=plan.available_until.astimezone(timezone.utc))),
        "report": _built_report(plan, result, stops, estimator, report_context,
                                start_at_first_game=start_at_first_game, origin_name=origin_name)
        if feasible and report_context is not None else None,
    }


def create_router(engine, assessor):
    router = APIRouter()

    @router.post("/route-builder/preview")
    def route_preview(payload: PreviewRequest, request: Request):
        with engine.connect() as connection:
            frozen = assessor.freeze(Transaction.platform(connection), request.state.principal_id,
                                     {"plan": wire(payload.input)})
        origin = payload.input.origin
        if origin is None and payload.start_at_first_game:
            # Begin validation from a real selected venue, then use the first ordered game.
            for raw in frozen.facts["venues"].values():
                venue = Venue.model_validate(raw)
                point = venue.routable_point or venue.point
                if point:
                    origin = RoutePoint(id=venue.id, coordinate_version=venue.coordinate_version, point=point)
                    break
        if origin is None:
            message = "The first game needs a mapped venue." if payload.start_at_first_game else "Choose a starting point."
            raise HTTPException(422, detail={"code": "START_POINT_REQUIRED", "message": message})
        try:
            plan = payload.input.plan(origin)
            domain, snapshot, events, venues, finances = assessor.validation_inputs(plan, frozen)
        except ValueError as error:
            raise HTTPException(422, detail={"code": "INVALID_ROUTE_POLICY",
                                            "message": "Check the route availability and driving settings."}) from error
        return preview(domain, snapshot, assessor.estimator, optimize=payload.optimize,
                       start_at_first_game=payload.start_at_first_game, origin_name=payload.origin_name,
                       game_dates=payload.game_dates,
                       report_context=(events, venues, finances) if payload.include_report else None)

    return router
