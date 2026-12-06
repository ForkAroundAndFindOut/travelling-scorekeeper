"""Register read-only discovery routes with an injected W2 catalog adapter."""

import re
from math import isfinite
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import ValidationError

from .catalog import BBox, CatalogReader, InvalidCursor
from .models import DataHealth, DiscoveryEvent, DiscoveryPage, Point, SearchFilters, VenueDetail


class Problem(Exception):
    def __init__(self, status: int, code: str, message: str, field: str | None = None):
        self.status = status
        self.body = dict(code=code, message=message)
        if field is not None:
            self.body["field"] = field


class DiscoveryRoute(APIRoute):
    """Return typed problems without reflecting private inputs into browser or proxy logs."""

    def get_route_handler(self):
        handle = super().get_route_handler()

        async def run(request: Request):
            try:
                response = await handle(request)
            except Problem as problem:
                response = JSONResponse(problem.body, status_code=problem.status)
            except RequestValidationError:
                response = JSONResponse(
                    {"code": "INVALID_REQUEST", "message": "Check the supplied fields."},
                    status_code=422,
                )
            response.headers["Cache-Control"] = "no-store"
            return response

        return run


def search_filters(
    fromUtc: Annotated[str | None, Query(max_length=40)] = None,
    untilUtc: Annotated[str | None, Query(max_length=40)] = None,
    localDateFrom: Annotated[str | None, Query(max_length=10)] = None,
    localDateThrough: Annotated[str | None, Query(max_length=10)] = None,
    sportId: str | None = None,
    leagueId: str | None = None,
    teamId: str | None = None,
    leagueIds: Annotated[list[str] | None, Query()] = None,
    radiusMiles: Annotated[float | None, Query(gt=0, allow_inf_nan=False)] = None,
    includeUnlocated: bool = True,
) -> SearchFilters:
    instant_shape = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)"
    for name, value in (("fromUtc", fromUtc), ("untilUtc", untilUtc)):
        if value is not None and re.fullmatch(instant_shape, value) is None:
            raise Problem(422, "INVALID_FILTERS", "Supply an RFC 3339 UTC instant.", name)
    for name, value in (("localDateFrom", localDateFrom), ("localDateThrough", localDateThrough)):
        if value is not None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
            raise Problem(422, "INVALID_FILTERS", "Supply a local ISO calendar date.", name)
    try:
        return SearchFilters.model_validate(dict(
            fromUtc=fromUtc, untilUtc=untilUtc, localDateFrom=localDateFrom,
            localDateThrough=localDateThrough, sportId=sportId, leagueId=leagueId, teamId=teamId,
            leagueIds=leagueIds or (), radiusMiles=radiusMiles, includeUnlocated=includeUnlocated,
        ))
    except ValidationError as error:
        message = str(error.errors()[0].get("ctx", {}).get("error", "Invalid discovery filters."))
        raise Problem(422, "INVALID_FILTERS", message) from None


def parse_bbox(raw: str | None) -> BBox | None:
    if raw is None:
        return None
    try:
        west, south, east, north = (float(value) for value in raw.split(","))
        if all(map(isfinite, (west, south, east, north))) and (
            -180 <= west <= 180 and -180 <= east <= 180 and -90 <= south <= north <= 90
        ):
            return west, south, east, north
    except ValueError:
        pass
    raise Problem(422, "INVALID_BBOX", "Supply west, south, east and north WGS84 bounds.", "bbox")


def search_position(
    bbox: Annotated[str | None, Query(max_length=160)] = None,
    originLatitude: Annotated[float | None, Query(ge=-90, le=90)] = None,
    originLongitude: Annotated[float | None, Query(ge=-180, le=180)] = None,
) -> tuple[BBox | None, Point | None]:
    if (originLatitude is None) != (originLongitude is None):
        raise Problem(422, "INVALID_ORIGIN", "Supply both origin coordinates.")
    origin = Point(latitude=originLatitude, longitude=originLongitude) if originLatitude is not None else None
    return parse_bbox(bbox), origin


def create_router(catalog: CatalogReader) -> APIRouter:
    router = APIRouter(route_class=DiscoveryRoute, tags=["discovery"])
    filters_type = Annotated[SearchFilters, Depends(search_filters)]
    position_type = Annotated[tuple[BBox | None, Point | None], Depends(search_position)]
    limit_type = Annotated[int, Query(ge=1, le=100)]
    cursor_type = Annotated[str | None, Query(max_length=160)]

    def read_page(filters, position, cursor, limit, page_by):
        bbox, origin = position
        if filters.radiusMiles is not None and origin is None:
            raise Problem(422, "INVALID_ORIGIN", "Set a starting point to search by distance.")
        try:
            return catalog.search(filters, bbox, origin, cursor, limit, page_by)
        except InvalidCursor as error:
            raise Problem(422, "INVALID_CURSOR", str(error), "cursor") from None

    @router.get("/events", response_model=DiscoveryPage)
    def list_events(filters: filters_type, position: position_type,
                    limit: limit_type = 24, cursor: cursor_type = None):
        return read_page(filters, position, cursor, limit, "events")

    @router.get("/venues", response_model=DiscoveryPage)
    def list_venues(filters: filters_type, position: position_type,
                    limit: limit_type = 24, cursor: cursor_type = None):
        return read_page(filters, position, cursor, limit, "venues")

    @router.get("/events/{event_id}", response_model=DiscoveryEvent)
    def event_detail(event_id: str):
        row = catalog.get_event(event_id)
        if row is None:
            raise Problem(404, "EVENT_NOT_FOUND", "Event not found.")
        return row

    @router.get("/venues/{venue_id}", response_model=VenueDetail)
    def venue_detail(venue_id: str, filters: filters_type):
        row = catalog.get_venue(venue_id, filters)
        if row is None:
            raise Problem(404, "VENUE_NOT_FOUND", "Venue not found.")
        return row

    @router.get("/discovery/data-health", response_model=DataHealth)
    def health():
        return catalog.data_health()

    return router
