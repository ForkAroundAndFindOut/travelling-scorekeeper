"""Private origin lookup and named points, with an injected source policy."""

from datetime import datetime
from typing import Annotated, Literal, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from backend.api.discovery.models import Point
from backend.api.discovery.router import DiscoveryRoute, Problem
from backend.api.pins.router import SavedItems, principal

OriginSource = Literal["map_pin", "device", "manual", "geocoded"]


class LookupUnavailable(Exception):
    pass


class LookupCandidate(BaseModel):
    label: str
    locality: str | None = None
    point: Point
    timeZones: list[str]


class LookupResults(BaseModel):
    status: Literal["ok", "unavailable"]
    candidates: list[LookupCandidate]
    attribution: str | None = None
    attributionUrl: str | None = None
    canSave: bool


class OriginLookup(Protocol):
    attribution: str | None
    attribution_url: str | None
    retention_ref: str | None

    def search(self, query: str) -> list[LookupCandidate]: ...


class TimeZoneResolver(Protocol):
    def zones(self, point: Point) -> list[str]: ...


class OriginInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    point: Point
    timeZone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    source: OriginSource

    @field_validator("timeZone")
    @classmethod
    def validate_zone(cls, value):
        try:
            return ZoneInfo(value).key
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Select a valid IANA time zone.") from None


class NamedOrigin(OriginInput):
    id: str
    createdAt: datetime
    retentionRef: str
    attribution: str | None = None
    attributionUrl: str | None = None


def create_router(store: SavedItems, lookup: OriginLookup | None = None,
                  zone_resolver: TimeZoneResolver | None = None) -> APIRouter:
    router = APIRouter(route_class=DiscoveryRoute, tags=["origins"])
    kind = "origin"

    @router.get("/origins/search", response_model=LookupResults)
    def search(request: Request, q: Annotated[str, Query(min_length=2, max_length=180)]):
        principal(request)
        if len(q.strip()) < 2:
            raise Problem(422, "INVALID_ORIGIN_QUERY", "Enter a city or address.", "q")
        if lookup is not None:
            try:
                return LookupResults(
                    status="ok", candidates=lookup.search(q.strip()), attribution=lookup.attribution,
                    attributionUrl=lookup.attribution_url, canSave=lookup.retention_ref is not None,
                )
            except LookupUnavailable:
                pass
        return LookupResults(status="unavailable", candidates=[], canSave=False)

    @router.post("/origins/resolve-zone", response_model=list[str])
    def resolve_zone(point: Point, request: Request):
        principal(request)
        return zone_resolver.zones(point) if zone_resolver is not None else []

    @router.get("/origins", response_model=list[NamedOrigin])
    def list_origins(request: Request):
        return store.list(principal(request), kind)

    @router.post("/origins", response_model=NamedOrigin)
    def save_origin(body: OriginInput, request: Request):
        owner = principal(request)
        if body.source == "geocoded" and (lookup is None or lookup.retention_ref is None):
            raise Problem(422, "ORIGIN_RETENTION_UNAVAILABLE", "This lookup does not support saved points.")
        zones = zone_resolver.zones(body.point) if zone_resolver is not None else []
        if zones and body.timeZone not in zones:
            raise Problem(422, "ORIGIN_TIME_ZONE_MISMATCH", "Select a time zone for this point.", "timeZone")
        retained = body.source == "geocoded"
        payload = body.model_dump() | {
            "retentionRef": lookup.retention_ref if retained else "owner-supplied-private-point",
            "attribution": lookup.attribution if retained else None,
            "attributionUrl": lookup.attribution_url if retained else None,
        }
        stored = store.save(owner, kind, body.name.casefold(), payload)
        if any(stored[field] != payload[field] for field in ("point", "timeZone", "source")):
            raise Problem(409, "ORIGIN_NAME_IN_USE", "A different point already uses this name.", "name")
        return stored

    @router.delete("/origins/{origin_id}", status_code=204)
    def delete_origin(origin_id: str, request: Request):
        if not store.delete(principal(request), kind, origin_id):
            raise Problem(404, "ORIGIN_NOT_FOUND", "Saved origin not found.")
        return Response(status_code=204)

    return router
