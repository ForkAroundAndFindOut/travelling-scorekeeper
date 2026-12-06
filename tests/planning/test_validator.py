"""Synthetic allocation and shared v1 boundary checks. No provider calls."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from contracts.v1.catalog import SportsEvent, Venue
from contracts.v1.fixtures import fixture_instances
from contracts.v1.planning import PlanInput, RoadEstimate

from backend.planning.timeline.allocate import State
from backend.planning.timeline.policy import HOUR, Policy, planning_day, split_driving
from backend.planning.validation.validator import FixedCommitment, Plan, Snapshot, advance, validate
from backend.planning.validation.wire import validate_v1
from backend.planning.windows.eligibility import (
    AssignmentRef, EventFacts, Override, WindowRule, evaluate, work_window,
)
from backend.routing.matrix.models import Estimate, Point, TravelPair

UTC = timezone.utc
ZONE = "UTC"
NETWORK = "synthetic-feasibility"
A = Point(35, -79, "1", "origin")
B = Point(35, -78, "1", "field")
C = Point(35, -77, "1", "terminal")
D = Point(35, -76, "1", "airport")
G = AssignmentRef("game-synthetic")
H = AssignmentRef("other-synthetic")
RULE = WindowRule(0, 30, 0)


def dt(hours, mins=0, day=1):
    return datetime(2026, 11, day, tzinfo=UTC) + timedelta(hours=hours, minutes=mins)


def event(ref=G, start=None, point=B, **changes):
    base = EventFacts(ref, "1", "test", start or dt(10), None, "confirmed", "scheduled",
                      point, ZONE, dt(0))
    return replace(base, **changes)


def snapshot(*events, **kwargs):
    return Snapshot(dt(0), NETWORK, {item.ref: item for item in events},
                    window_rules={"test": RULE}, **kwargs)


def plan(*refs, opening=None, closing=None, **changes):
    return Plan(A, ZONE, opening or dt(4), closing or dt(36), tuple(refs), **changes)


def road(a=A, b=B, duration=HOUR, **changes):
    base = Estimate(TravelPair(a, b), "ok", duration, 50_000, "synthetic", dt(0), NETWORK)
    return replace(base, **changes)


def roads(*edges):
    return {edge.pair: edge for edge in edges}


def test_eligibility_resolves_only_provenance_backed_fields_and_keeps_stale_required():
    facts = event(time_confidence="tbd", point=None)
    assert evaluate(G, facts, "unassessed", dt(0)).reasons == ("TIME_UNCONFIRMED", "LOCATION_UNVERIFIED")
    time_fix = Override("user-confirmed", dt(0), start=dt(10))
    assert evaluate(G, facts, "unassessed", dt(0), time_fix).reasons == ("LOCATION_UNVERIFIED",)
    confirmed = replace(time_fix, point=A, zone=ZONE)
    result = evaluate(G, facts, "confirmed", dt(0), confirmed)
    assert result.status == "eligible"
    assert work_window(G, result, WindowRule(60, 135, 30, 15)).release == dt(13)
    stale = replace(facts, valid_until=dt(0))
    stale_result = validate(plan(G, required=frozenset({G})),
                            snapshot(stale, overrides={G: confirmed}), {})
    assert stale_result.status == "infeasible"
    assert {item.code for item in stale_result.violations} == {"EVENT_STALE", "REQUIRED_CONFLICT"}


@pytest.mark.parametrize(("status", "assignment", "expected"), [
    ("postponed", "confirmed", "EVENT_POSTPONED"),
    ("cancelled", "confirmed", "EVENT_CANCELLED"),
    ("scheduled", "unavailable", "ASSIGNMENT_UNAVAILABLE"),
    ("scheduled", "completed", "ASSIGNMENT_COMPLETED"),
])
def test_ineligible_required_conflict_is_retained(status, assignment, expected):
    result = validate(plan(G, required=frozenset({G})),
                      snapshot(event(status=status), assignment_states={G: assignment}), {})
    assert result.status == "infeasible"
    assert [(item.code, item.refs) for item in result.violations] == [(expected, (G,)), ("REQUIRED_CONFLICT", (G,))]


@pytest.mark.parametrize(("month", "day", "boundary_hour", "day_hours"), [
    (3, 8, 8, 23),
    (11, 1, 9, 25),
])
def test_0400_day_split_on_dst_switch(month, day, boundary_hour, day_hours):
    zone = ZoneInfo("America/New_York")
    # In both cases travel spans 03:00 to 05:00 locally. UTC boundary differs by season.
    boundary = datetime(2026, month, day, boundary_hour, tzinfo=UTC)
    start, end = boundary - timedelta(hours=1), boundary + timedelta(hours=1)
    result = list(split_driving(start, end, zone))
    assert tuple(value for _, value in result) == (3600, 3600)
    assert result[0][0] == planning_day(start, zone)
    assert result[1][0] == planning_day(boundary, zone)
    # The calendar is 23/25 hours between successive 04:00 boundaries.
    prior = datetime(2026, month, day - 1, 4, tzinfo=zone) if day > 1 else (
        datetime(2026, 10, 31, 4, tzinfo=zone)
    )
    full_day = tuple(split_driving(prior, boundary, zone))
    assert full_day[0][1] == day_hours * HOUR


def test_16_hours_drive_is_hard_limit_and_duty_is_advisory():
    sixteen = road(duration=16 * HOUR)
    window = plan(G, closing=dt(27), policy=Policy(max_daily_drive_hours=16))
    facts = snapshot(event(start=dt(26)))
    result = validate(window, facts, roads(sixteen))
    assert result.status == "feasible"
    assert result.metrics["driveSeconds"] == 16 * HOUR
    assert result.metrics["breakSeconds"] == 7 * 900
    assert result.metrics["contingencySeconds"] == 16 * HOUR // 5
    assert result.metrics["maxDutySeconds"] > 16 * HOUR
    assert [warning.code for warning in result.warnings] == ["DUTY_ADVISORY", "DRIVE_PREFERENCE_EXCEEDED"]
    assert sum(item.distance_meters is not None for item in result.timeline) == 1
    assert result.metrics["distanceMeters"] == sixteen.base_meters
    harder = validate(window, facts, roads(replace(sixteen, base_seconds=16 * HOUR + 1)))
    assert [item.code for item in harder.violations] == ["DAILY_DRIVE_LIMIT"]
    explicit = replace(window, policy=Policy(max_daily_drive_hours=16, max_duty_span_hours=16))
    assert validate(explicit, facts, roads(sixteen)).status == "infeasible"


def test_required_overlap_final_and_revision_conflicts():
    result = validate(plan(G, H, final=G, required=frozenset({G, H})),
                      snapshot(event(), event(H, dt(10, 15), point=A)), {})
    assert result.status == "infeasible"
    assert {item.code for item in result.violations} == {"REQUIRED_CONFLICT", "FINAL_NOT_LAST", "OVERLAP"}
    assert validate(plan(G), snapshot(event(), expected_revisions={G: "2"}), {}).violations[0].code == "EVENT_CHANGED"


def test_expired_and_unknown_remain_indeterminate_and_same_site_is_zero():
    expired = road(expires_at=dt(0))
    invalid = replace(expired, expires_at=None, network_version="old-network")
    for estimate, reason in ((expired, "ESTIMATE_EXPIRED"), (invalid, "ESTIMATE_VERSION_MISMATCH")):
        result = validate(plan(G, required=frozenset({G})), snapshot(event()), roads(estimate))
        assert (result.status, result.violations[0].reason) == ("indeterminate", reason)
    result = validate(plan(G), snapshot(event(point=A)), {})
    assert result.status == "feasible"
    assert (result.metrics["driveSeconds"], result.metrics["contingencySeconds"]) == (0, 0)
    assert result.road_legs[0].source == "same_location"


def test_fractional_snapshot_preserves_expiry_and_reserves_whole_seconds_outward():
    clock = dt(0) + timedelta(microseconds=500_000)
    facts = replace(snapshot(event(start=dt(10) + timedelta(microseconds=250_000))), as_of=clock)
    valid = road(expires_at=dt(0) + timedelta(microseconds=600_000))
    result = validate(plan(G), facts, roads(valid))
    assert result.status == "feasible"
    assert result.windows[0].arrival == dt(10)
    assert result.windows[0].release == dt(10, 30) + timedelta(seconds=1)
    expired = replace(valid, expires_at=clock)
    assert validate(plan(G), facts, roads(expired)).violations[0].reason == "ESTIMATE_EXPIRED"


def test_only_moving_first_departure_preserves_the_hard_duty_window():
    facts = snapshot(event(start=dt(18)))
    edge = roads(road())
    base = plan(G, opening=dt(12), policy=Policy(max_duty_span_hours=3))
    assert validate(replace(base, departure_by_anchor={G: dt(12)}), facts, edge).status == "infeasible"
    result = validate(base, facts, edge)
    assert result.status == "feasible"
    assert result.timeline[0].start == dt(16, 45)
    assert result.slack_seconds == (0,)


def test_only_rest_before_departure_can_follow_used_duty():
    previous = State(A, dt(12), ZONE, duty_start=dt(4), duty_drive=HOUR,
                     driving_day=planning_day(dt(12), ZoneInfo(ZONE)), day_drive=HOUR)
    facts = snapshot(event(start=dt(21, 15)))
    edges = roads(road())
    base = plan(G, opening=dt(12), prior=previous, policy=Policy(max_duty_span_hours=8))
    result = validate(base, facts, edges)
    assert result.status == "feasible"
    rest = result.timeline[0]
    assert (rest.kind, rest.start, rest.end) == ("rest", dt(12), dt(20))
    anchor = work_window(G, evaluate(G, facts.events[G], "unassessed", dt(0)), RULE)
    next_state = advance(previous, anchor, edges, base.policy, network_version=NETWORK, as_of=dt(0)).states[0]
    assert next_state.timeline == result.timeline
    assert not advance(previous, anchor, edges, base.policy, network_version=NETWORK, as_of=dt(0),
                       departure=dt(12)).states


def test_day_boundary_does_not_reset_duty_drive():
    policy = Policy(max_daily_drive_hours=1)
    previous = State(A, dt(3, 45, day=2), ZONE, duty_start=dt(2, day=2), duty_drive=HOUR,
                     driving_day=planning_day(dt(3, 45, day=2), ZoneInfo(ZONE)), day_drive=HOUR)
    wait_policy = plan(G, opening=previous.release, closing=dt(14, day=2), prior=previous, policy=policy)
    edges = roads(road(duration=30 * 60))
    fails = validate(wait_policy, snapshot(event(start=dt(5, day=2))), edges)
    assert fails.status == "infeasible"
    assert fails.violations[0].code == "REST_LIMIT"
    works = validate(wait_policy, snapshot(event(start=dt(13, day=2))), edges)
    assert works.status == "feasible"
    assert works.metrics["restSeconds"] == 8 * HOUR


def test_only_rest_during_the_road_leg_can_fit_two_duty_allowances():
    opening = dt(3, day=2)
    arrival = dt(13, 24, day=2)
    base = plan(G, opening=opening, closing=dt(14, day=2), policy=Policy(max_daily_drive_hours=1))
    result = validate(base, snapshot(event(start=arrival)), roads(road(duration=2 * HOUR)))
    assert result.status == "feasible"
    driving = [item for item in result.timeline if item.kind == "drive"]
    assert [(item.start, item.end) for item in driving] == [
        (dt(3, day=2), dt(4, day=2)), (dt(12, day=2), dt(13, day=2)),
    ]
    between = [item for item in result.timeline if item.kind == "rest"]
    assert [(item.start, item.end) for item in between] == [(dt(4, day=2), dt(12, day=2))]
    assert driving[0].leg_id == driving[1].leg_id


def test_fixed_flight_margins_relocate_and_expense_appears_once():
    flight = FixedCommitment("flight", "flight", B, C, ZONE, "America/New_York",
                             dt(10), dt(12), 3600, 1800, "fare", True)
    work = event(start=dt(13, 15), point=D)
    edges = roads(road(), road(C, D, 30 * 60))
    base = plan(G, fixed=(flight,))
    result = validate(base, snapshot(work), edges)
    assert result.status == "feasible"
    assert [item.pair for item in result.road_legs] == [TravelPair(A, B), TravelPair(C, D)]
    assert [item.expense_ref for item in result.timeline if item.expense_ref] == ["fare"]
    assert [(item.start, item.end) for item in result.timeline if item.kind == "margin"] == [
        (dt(9), dt(10)), (dt(12), dt(12, 30)),
    ]
    assert next(item for item in result.timeline if item.start == dt(12)).display_zone == "America/New_York"
    missed = validate(base, snapshot(replace(work, start=dt(13, 14))), edges)
    assert (missed.status, missed.violations[0].code) == ("infeasible", "TRAVEL_GAP")


def test_shared_w0_fixture_projects_to_v1_validation():
    fixtures = fixture_instances()
    plan_value = next(value for _, name, value in fixtures if name == "PlanInput")
    game = next(value for _, name, value in fixtures if name == "SportsEvent" and value["id"] == "game-west")
    venue = next(value for _, name, value in fixtures if name == "Venue" and value["id"] == game["venueId"])
    edge = next(value for key, _, value in fixtures if key == "road-west")
    outcome = validate_v1(PlanInput.model_validate({**plan_value, "orderedRefs": [{"eventId": game["id"]}]}),
                          events={game["id"]: SportsEvent.model_validate(game)},
                          venues={venue["id"]: Venue.model_validate(venue)},
                          estimates=[RoadEstimate.model_validate(edge)], as_of=RoadEstimate.model_validate(edge).calculated_at,
                          network_version=edge["networkVersion"])
    assert outcome.status == "feasible"
    assert outcome.model_dump(mode="json", by_alias=True)["legEstimates"][0]["distanceMeters"] == 155_000
