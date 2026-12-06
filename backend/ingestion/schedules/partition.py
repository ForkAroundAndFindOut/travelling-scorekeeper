"""Date windows, provider paging and refresh cadence."""

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from typing import Protocol


def instant(value: str) -> datetime:
    if "T" not in value or not value.endswith(("Z", "+00:00")):
        raise ValueError("Timestamp must use RFC 3339 UTC")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def stamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class Partition:
    competition: str
    season: str
    phase: str
    start: date
    until: date

    def __post_init__(self):
        if self.start >= self.until:
            raise ValueError("Expected a nonempty date range [from, until)")

    def as_dict(self):
        return {"competitionId": self.competition, "seasonId": self.season, "phase": self.phase,
                "from": self.start.isoformat(), "until": self.until.isoformat(), "timeZone": "UTC"}

    def identity(self):
        return tuple(self.as_dict().values())


def partitions(competition, season, phase, start, until):
    if start >= until:
        raise ValueError("Expected from before until")
    while start < until:
        stop = min(until, start + timedelta(days=7 - start.weekday()))
        yield Partition(competition, season, phase, start, stop)
        start = stop


def in_partition(event, scope):
    start = event.get("startUtc")
    finish = event.get("endUtc")
    local_date = event.get("localDate") or event.get("sourceLocalDate")
    day = instant(start).date() if start else date.fromisoformat(local_date) if local_date else None
    end_day = date.fromisoformat(event["localDateThrough"]) if event.get("localDateThrough") else day
    if event.get("eventKind") == "tournament":
        if start and finish:
            beginning = datetime.combine(scope.start, time.min, timezone.utc)
            end = datetime.combine(scope.until, time.min, timezone.utc)
            return instant(start) < end and beginning < instant(finish)
        return day is not None and day < scope.until and scope.start <= end_day
    return day is None or scope.start <= day < scope.until


def refresh_interval(scope, now):
    lead = datetime.combine(scope.start, time.min, timezone.utc) - now
    for days, hours in [(1, 1), (7, 6), (30, 24), (90, 72)]:
        if lead <= timedelta(days=days):
            return timedelta(hours=hours)
    return timedelta(days=7)


@dataclass(frozen=True)
class SourcePage:
    events: tuple[dict, ...]
    venue_observations: tuple[dict, ...] = ()
    cursor: str | None = None
    status: str = "complete"
    expected_count: int | None = None
    source_updated_at: str | None = None
    warnings: tuple[str, ...] = ()


class ScheduleProvider(Protocol):
    source_id: str
    asset_version: str
    rights_reference: str
    retention_reference: str

    def fetch_events(self, scope: Partition, cursor: str | None) -> SourcePage: ...


@dataclass(frozen=True)
class Retrieval:
    status: str
    events: tuple[dict, ...] = ()
    venues: tuple[dict, ...] = ()
    source_updated_at: str | None = None
    warnings: tuple[str, ...] = ()


def retrieve(provider: ScheduleProvider, scope: Partition, *, max_requests=100) -> Retrieval:
    remaining = max_requests

    def load(partition):
        nonlocal remaining
        events, venues, cursors, warnings = [], [], set(), []
        cursor = None
        expected_count = None
        updated_at = None
        while remaining:
            remaining -= 1
            page = provider.fetch_events(partition, cursor)
            warnings.extend(page.warnings)
            if page.status == "capped" and (partition.until - partition.start).days > 1:
                middle = partition.start + (partition.until - partition.start) // 2
                left = load(replace(partition, until=middle))
                right = load(replace(partition, start=middle))
                complete = left.status == right.status == "complete"
                times = [left.source_updated_at, right.source_updated_at]
                minimum = min(times, key=instant) if all(times) else None
                return Retrieval("complete" if complete else "partial",
                                 left.events + right.events, left.venues + right.venues,
                                 minimum, tuple(warnings) + left.warnings + right.warnings)
            if page.status != "complete":
                return Retrieval(page.status, warnings=tuple(warnings))
            if cursor is None:
                expected_count, updated_at = page.expected_count, page.source_updated_at
            elif ((page.expected_count is not None and expected_count != page.expected_count)
                  or (page.source_updated_at is not None and updated_at != page.source_updated_at)):
                return Retrieval("partial", warnings=("page metadata changed",))
            events.extend(page.events)
            venues.extend(page.venue_observations)
            if page.cursor is None:
                if expected_count is not None and len(events) != expected_count:
                    return Retrieval("partial", warnings=("provider total mismatch",))
                return Retrieval("complete", tuple(events), tuple(venues), updated_at, tuple(warnings))
            if page.cursor in cursors:
                return Retrieval("partial", warnings=("repeated cursor",))
            cursors.add(page.cursor)
            cursor = page.cursor
        return Retrieval("partial", warnings=("source request budget exhausted",))

    return load(scope)
