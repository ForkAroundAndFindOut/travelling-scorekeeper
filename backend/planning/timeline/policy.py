"""UTC elapsed-time arithmetic and origin-zone planning-day boundaries."""

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from backend.planning.windows.eligibility import instant

HOUR = 3600
ADVISORY_DUTY = 16 * HOUR
POLICY_VERSION = "drive-v1"


@dataclass(frozen=True)
class Policy:
    max_daily_drive_hours: int = 12
    minimum_rest_hours: int = 8
    max_duty_span_hours: int | None = None
    continuous_drive_seconds: int = 2 * HOUR
    break_seconds: int = 900
    min_contingency_seconds: int = 900
    contingency_percent: int = 20
    soft_daily_drive_hours: int = 6

    def __post_init__(self):
        for value, lower, upper in (
            (self.max_daily_drive_hours, 1, 16),
            (self.minimum_rest_hours, 1, None),
            (self.continuous_drive_seconds, 1, 2 * HOUR),
            (self.break_seconds, 900, None),
            (self.min_contingency_seconds, 0, None),
            (self.contingency_percent, 0, None),
            (self.soft_daily_drive_hours, 1, 16),
        ):
            if type(value) is not int or value < lower or (upper is not None and value > upper):
                raise ValueError("invalid road policy constraint")
        if self.max_duty_span_hours is not None and (
            type(self.max_duty_span_hours) is not int or not 1 <= self.max_duty_span_hours <= 24
        ):
            raise ValueError("duty cap must be a whole hour between 1 and 24")

    @property
    def drive_cap(self) -> int:
        return self.max_daily_drive_hours * HOUR

    @property
    def rest(self) -> int:
        return self.minimum_rest_hours * HOUR

    @property
    def duty_cap(self) -> int:
        return (self.max_duty_span_hours or 24) * HOUR

    def contingency(self, drive: int) -> int:
        return max(self.min_contingency_seconds, (drive * self.contingency_percent + 99) // 100) if drive else 0


def seconds(start: datetime, end: datetime) -> int:
    return int((end - start).total_seconds())


def add(at: datetime, count: int) -> datetime:
    return at + timedelta(seconds=count)


def planning_day(at: datetime, zone: ZoneInfo):
    local = instant(at).astimezone(zone)
    return local.date() - timedelta(days=local.hour < 4)


def next_boundary(at: datetime, zone: ZoneInfo) -> datetime:
    day = planning_day(at, zone) + timedelta(days=1)
    return instant(datetime.combine(day, time(4), zone))


def split_driving(start: datetime, end: datetime, zone: ZoneInfo):
    current = instant(start)
    end = instant(end)
    while current < end:
        stop = min(end, next_boundary(current, zone))
        yield planning_day(current, zone), seconds(current, stop)
        current = stop
