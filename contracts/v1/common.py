from datetime import datetime, timezone
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StrictInt, WithJsonSchema, model_validator
from pydantic.alias_generators import to_camel

UTC = timezone.utc


def parse_utc(value: object) -> datetime:
    if isinstance(value, str):
        if "T" not in value or not value.endswith(("Z", "+00:00")):
            raise ValueError("expected an RFC 3339 UTC instant")
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime) or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError("expected an RFC 3339 UTC instant")
    return value.astimezone(UTC)


def check_zone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("expected an IANA time zone") from exc
    return value


UtcInstant = Annotated[datetime, BeforeValidator(parse_utc), WithJsonSchema({
    "type": "string", "format": "date-time", "pattern": "T.*(?:Z|[+]00:00)$",
})]
TimeZone = Annotated[str, AfterValidator(check_zone)]
Id = Annotated[str, Field(min_length=1)]
Count = Annotated[StrictInt, Field(ge=0)]
Revision = Annotated[StrictInt, Field(ge=1)]
Seconds = Count
Meters = Count
Cents = StrictInt


class WireModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, alias_generator=to_camel)


class Point(WireModel):
    latitude: Annotated[float, Field(ge=-90, le=90)]
    longitude: Annotated[float, Field(ge=-180, le=180)]


class TimeWindow(WireModel):
    from_utc: UtcInstant
    until_utc: UtcInstant

    @model_validator(mode="after")
    def check_bounds(self):
        if self.from_utc >= self.until_utc:
            raise ValueError("fromUtc must be earlier than untilUtc")
        return self


class AssignmentRef(WireModel):
    event_id: Id
    session_id: Id | None = None

    def key(self) -> tuple[str, str]:
        return self.event_id, self.session_id or ""


class Problem(WireModel):
    code: Id
    message: str
    field: str | None = None
    details: dict[str, object] | None = None
    trace_id: str | None = None
