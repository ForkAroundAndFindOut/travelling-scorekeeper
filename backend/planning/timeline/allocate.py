"""Deterministic interval allocator shared by manual and generated plans."""

from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from backend.planning.timeline.policy import (
    ADVISORY_DUTY, Policy, add, next_boundary, planning_day, seconds,
)
from backend.planning.windows.eligibility import AssignmentRef
from backend.routing.matrix.models import Estimate, Point

Kind = Literal["drive", "contingency", "break", "work", "work_buffer", "transit", "margin", "wait", "rest"]


@dataclass(frozen=True)
class Segment:
    start: datetime
    end: datetime
    kind: Kind
    display_zone: str
    source: str
    assignment_ref: AssignmentRef | None = None
    commitment_id: str | None = None
    expense_ref: str | None = None
    billable: bool = False
    leg_id: str | None = None
    distance_meters: int | None = None
    work_phase: str | None = None


@dataclass(frozen=True)
class State:
    location: Point
    release: datetime
    trip_zone: str
    duty_start: datetime | None = None
    duty_drive: int = 0
    continuous_drive: int = 0
    driving_day: date | None = None
    day_drive: int = 0
    duty_history: tuple[int, ...] = ()
    timeline: tuple[Segment, ...] = ()
    fixed_progress: tuple[str, ...] = ()
    required_progress: frozenset[AssignmentRef] = frozenset()
    first_departure: datetime | None = None
    road_legs: tuple[Estimate, ...] = ()
    connection_slack: tuple[int, ...] = ()

    def day_total(self, at: datetime) -> int:
        return self.day_drive if self.driving_day == planning_day(at, ZoneInfo(self.trip_zone)) else 0


def append(state, end, kind, *, source="policy", zone=None, **metadata):
    if end == state.release:
        return state
    item = Segment(state.release, end, kind, zone or state.trip_zone, source, **metadata)
    return replace(state, release=end, timeline=(*state.timeline, item))


def idle(state: State, until: datetime, policy: Policy, *, take_rest: bool) -> State | None:
    gap = seconds(state.release, until)
    if gap < 0:
        return None
    if state.duty_start is None:
        return replace(state, release=until) if state.first_departure is None else append(state, until, "wait")
    if take_rest and gap >= policy.rest:
        elapsed = seconds(state.duty_start, state.release)
        rested = append(state, add(state.release, policy.rest), "rest")
        return idle(replace(rested, duty_start=None, duty_drive=0, continuous_drive=0,
                            duty_history=(*state.duty_history, elapsed)), until, policy, take_rest=False)
    if seconds(state.duty_start, until) > policy.duty_cap:
        return None
    # Ordinary waiting remains on duty. A designated break is allocated separately.
    return append(state, until, "wait")


def wait_options(state: State, until: datetime, policy: Policy):
    can_rest = state.duty_start is not None and seconds(state.release, until) >= policy.rest
    for take_rest in (False, True) if can_rest else (False,):
        waiting = idle(state, until, policy, take_rest=take_rest)
        if waiting is not None:
            yield waiting


def active(state: State, until: datetime, kind: Kind, policy: Policy, *, source="policy", zone=None,
           **metadata) -> State | None:
    if until < state.release:
        return None
    start = state.duty_start or state.release
    if seconds(start, until) > policy.duty_cap:
        return None
    timeline = state.timeline
    release = state.release
    if until != state.release:
        item = Segment(state.release, until, kind, zone or state.trip_zone, source, **metadata)
        timeline = (*timeline, item)
        release = until
    return replace(state, release=release, timeline=timeline, duty_start=start,
                   first_departure=state.first_departure or state.release)


def _departures(state, deadline, lower_bound, policy):
    latest = add(deadline, -lower_bound)
    if state.release > latest:
        return ()
    times = {state.release, latest}
    if state.duty_start is not None:
        times.add(add(state.release, policy.rest))
        times.add(add(state.duty_start, policy.duty_cap - lower_bound))
    zone = ZoneInfo(state.trip_zone)
    boundary = next_boundary(state.release, zone)
    while boundary <= deadline:
        times.update((boundary, add(boundary, -lower_bound),
                      add(boundary, -policy.rest), add(boundary, -policy.break_seconds)))
        boundary = next_boundary(boundary, zone)
    return sorted(at for at in times if state.release <= at <= latest)


def _route_from(state, drive, contingency, deadline, policy, source, metadata, *, allow_pre_drive_rest=True):
    zone = ZoneInfo(state.trip_zone)
    frontier = [(state, drive, allow_pre_drive_rest)]
    visited = set()
    while frontier:
        current, remaining, may_rest = frontier.pop()
        if add(current.release, remaining + contingency) > deadline:
            continue
        day = planning_day(current.release, zone)
        day_drive = current.day_drive if current.driving_day == day else 0
        key = (current.release, remaining, current.duty_start, current.duty_drive,
               day_drive, current.continuous_drive)
        if key in visited:
            continue
        visited.add(key)
        if remaining == 0:
            result = (active(current, add(current.release, contingency), "contingency", policy, source=source,
                             leg_id=metadata["leg_id"])
                      if contingency else current)
            if result is not None:
                yield result
            continue

        boundary = next_boundary(current.release, zone)
        within_day = policy.drive_cap - day_drive
        within_duty = policy.drive_cap - current.duty_drive
        continuous = policy.continuous_drive_seconds - current.continuous_drive
        duty_end = add(current.duty_start or current.release, policy.duty_cap)
        limit = min(remaining, within_day, within_duty, continuous,
                    seconds(current.release, boundary), seconds(current.release, duty_end))
        if current.duty_start is not None and may_rest:
            until = add(current.release, policy.rest)
            if within_day == 0:
                until = max(until, boundary)
            off_duty = idle(current, until, policy, take_rest=True)
            if off_duty is not None:
                frontier.append((off_duty, remaining, False))

        if within_day == 0:
            idle_to_boundary = idle(current, boundary, policy, take_rest=True)
            if idle_to_boundary is not None:
                frontier.append((idle_to_boundary, remaining, True))
            if continuous == 0 and within_duty > 0:
                after_break = active(current, add(current.release, policy.break_seconds), "break",
                                     policy, leg_id=metadata["leg_id"])
                if after_break is not None:
                    frontier.append((replace(after_break, continuous_drive=0), remaining, True))
            continue
        if continuous == 0 and within_duty > 0:
            until = add(current.release, policy.break_seconds)
            after_break = active(current, until, "break", policy, leg_id=metadata["leg_id"])
            if after_break is not None:
                frontier.append((replace(after_break, continuous_drive=0), remaining, True))
        if limit <= 0:
            continue
        moved = active(current, add(current.release, limit), "drive", policy, source=source, billable=True,
                       leg_id=metadata["leg_id"], distance_meters=metadata["meters"] if remaining == drive else None)
        frontier.append((replace(moved, driving_day=day, day_drive=day_drive + limit,
                                 duty_drive=current.duty_drive + limit,
                                 continuous_drive=current.continuous_drive + limit), remaining - limit, True))


def drive_options(state, drive, deadline, policy, source, departure=None, *, leg_id=None, meters=None):
    if drive == 0:
        if departure is None:
            yield state
        elif departure <= deadline:
            yield from wait_options(state, departure, policy)
        return
    contingency = policy.contingency(drive)
    metadata = {"leg_id": leg_id, "meters": meters}
    latest_lower_bound = drive + contingency
    starts = (departure,) if departure is not None else _departures(state, deadline, latest_lower_bound, policy)
    # First pass obtains valid elapsed allocations. Work backwards from their occupied
    # lengths as a second pass so later departures and earlier rest remain represented.
    refined = set()
    for start in starts:
        for waiting in wait_options(state, start, policy):
            for result in _route_from(waiting, drive, contingency, deadline, policy, source, metadata,
                                      allow_pre_drive_rest=departure is None):
                yield result
                if departure is None:
                    refined.add(add(deadline, -seconds(start, result.release)))
    for start in sorted(refined.difference(starts)):
        for waiting in wait_options(state, start, policy):
            yield from _route_from(waiting, drive, contingency, deadline, policy, source, metadata)


def duty_spans(state: State) -> tuple[int, ...]:
    if state.duty_start is None:
        return state.duty_history
    return (*state.duty_history, seconds(state.duty_start, state.release))


def state_order(state: State):
    advisory = sum(duration > ADVISORY_DUTY for duration in duty_spans(state))
    elapsed = seconds(state.first_departure or state.release, state.release)
    rests = sum(item.kind == "rest" for item in state.timeline)
    return advisory, elapsed, rests
