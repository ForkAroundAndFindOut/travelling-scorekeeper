"""Assignment eligibility and buffered reservation windows for frozen facts."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from backend.routing.matrix.models import Point


@dataclass(frozen=True, order=True)
class AssignmentRef:
    event_id: str
    session_id: str | None = None


@dataclass(frozen=True)
class EventFacts:
    ref: AssignmentRef
    revision: str
    sport: str
    start: datetime | None
    end: datetime | None
    time_confidence: str
    status: str
    point: Point | None
    zone: str | None
    verified_at: datetime
    valid_until: datetime | None = None
    conditional: bool = False


@dataclass(frozen=True)
class Override:
    source: str
    confirmed_at: datetime
    start: datetime | None = None
    end: datetime | None = None
    point: Point | None = None
    zone: str | None = None

    def __post_init__(self):
        if not self.source.strip():
            raise ValueError("confirmed overrides require provenance")
        if self.end is not None and self.start is None:
            raise ValueError("override end requires a start")
        if (self.point is None) != (self.zone is None):
            raise ValueError("override point and zone must be supplied together")
        instant(self.confirmed_at)
        if self.start is not None:
            instant(self.start)
        if self.end is not None and instant(self.end) <= instant(self.start):
            raise ValueError("override end must follow the start")


@dataclass(frozen=True)
class Eligibility:
    status: Literal["eligible", "ineligible", "unresolved"]
    reasons: tuple[str, ...] = ()
    start: datetime | None = None
    end: datetime | None = None
    point: Point | None = None
    zone: str | None = None
    time_source: str | None = None
    point_source: str | None = None
    assignment_state: str = "unassessed"


def instant(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("timezone-aware timestamp required")
    return value.astimezone(timezone.utc)


def floor_second(value: datetime) -> datetime:
    return instant(value).replace(microsecond=0)


def ceil_second(value: datetime) -> datetime:
    return floor_second(value) + timedelta(seconds=bool(value.microsecond))


def evaluate(ref, frozen_facts, assignment_state, as_of, override=None) -> Eligibility:
    as_of = instant(as_of)
    facts = frozen_facts
    if assignment_state in {"unavailable", "completed"}:
        return Eligibility("ineligible", ("ASSIGNMENT_" + assignment_state.upper(),),
                           assignment_state=assignment_state)
    if facts is None or facts.ref != ref:
        return Eligibility("unresolved", ("EVENT_MISSING",), assignment_state=assignment_state)
    if instant(facts.verified_at) > as_of:
        return Eligibility("unresolved", ("EVENT_NOT_YET_KNOWN",), assignment_state=assignment_state)
    if facts.status in {"cancelled", "postponed", "completed", "in_progress"}:
        return Eligibility("ineligible", ("EVENT_" + facts.status.upper(),),
                           assignment_state=assignment_state)

    reasons = []
    if facts.valid_until is not None and as_of >= instant(facts.valid_until):
        reasons.append("EVENT_STALE")
    if facts.status != "scheduled":
        reasons.append("EVENT_STATUS_UNCONFIRMED")
    if facts.conditional:
        reasons.append("EVENT_CONDITIONAL")
    if override is not None and instant(override.confirmed_at) > as_of:
        override = None
    time_override = override is not None and override.start is not None
    point_override = override is not None and override.point is not None
    start, end = (override.start, override.end) if time_override else (facts.start, facts.end)
    point, zone = (override.point, override.zone) if point_override else (facts.point, facts.zone)
    start = instant(start) if start else None
    end = instant(end) if end else None
    if start is None or (not time_override and facts.time_confidence != "confirmed") or (
        end is not None and start is not None and end <= start
    ):
        reasons.append("TIME_UNCONFIRMED")
    elif start < as_of:
        return Eligibility("ineligible", (*reasons, "EVENT_IN_PAST"),
                           assignment_state=assignment_state)
    if point is None or zone is None:
        reasons.append("LOCATION_UNVERIFIED")
    else:
        ZoneInfo(zone)
    return Eligibility("unresolved" if reasons else "eligible", tuple(reasons), start, end,
                       point, zone, override.source if time_override else "catalog",
                       override.source if point_override else "catalog", assignment_state)


@dataclass(frozen=True)
class WindowRule:
    setup_minutes: int
    game_minutes: int
    teardown_minutes: int
    overrun_minutes: int = 0

    def __post_init__(self):
        values = (self.setup_minutes, self.game_minutes, self.teardown_minutes, self.overrun_minutes)
        if any(type(value) is not int or value < 0 for value in values) or self.game_minutes == 0:
            raise ValueError("window rules require valid integer minute durations")


FOOTBALL = WindowRule(90, 210, 30)
BASKETBALL = WindowRule(60, 135, 30)


@dataclass(frozen=True)
class WorkWindow:
    ref: AssignmentRef
    arrival: datetime
    start: datetime
    expected_release: datetime
    release: datetime
    point: Point
    zone: str
    source: str
    event_end: datetime | None = None


def work_window(ref: AssignmentRef, eligibility: Eligibility, rule: WindowRule | None) -> WorkWindow:
    if eligibility.status != "eligible" or eligibility.start is None or (
        eligibility.point is None or eligibility.zone is None or eligibility.time_source is None
    ):
        raise ValueError("work windows require eligible facts")
    start = floor_second(eligibility.start)
    if rule is None and eligibility.end is None:
        raise ValueError("work rule or confirmed end is required")
    arrival = start - timedelta(minutes=rule.setup_minutes if rule else 0)
    event_end = ceil_second(eligibility.end or (eligibility.start + timedelta(minutes=rule.game_minutes)))
    expected_release = event_end + timedelta(minutes=rule.teardown_minutes if rule else 0)
    release = expected_release + timedelta(minutes=rule.overrun_minutes if rule else 0)
    return WorkWindow(ref, arrival, start, expected_release, release, eligibility.point,
                      eligibility.zone, eligibility.time_source, event_end)
