"""Owner-scoped bookmarks, independent of planning selections."""

import json
from datetime import datetime
from typing import Annotated, Protocol

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, StringConstraints

from backend.api.discovery.catalog import CatalogReader
from backend.api.discovery.models import SearchFilters
from backend.api.discovery.router import DiscoveryRoute, Problem

Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]


class SavedItems(Protocol):
    def list(self, owner: str, kind: str) -> list[dict]: ...
    def save(self, owner: str, kind: str, item_key: str, payload: dict) -> dict: ...
    def delete(self, owner: str, kind: str, identifier: str) -> bool: ...


def principal(request: Request) -> str:
    owner = getattr(request.state, "principal_id", None)
    if not isinstance(owner, str) or not owner.strip():
        raise Problem(401, "AUTHENTICATION_REQUIRED", "Sign in to access saved items.")
    return owner


class BookmarkInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    venueId: Identifier
    eventId: Identifier | None = None
    notes: Annotated[str, StringConstraints(max_length=2000)] = ""


class Bookmark(BookmarkInput):
    id: str
    createdAt: datetime


def create_router(store: SavedItems, catalog: CatalogReader) -> APIRouter:
    router = APIRouter(route_class=DiscoveryRoute, tags=["pins"])
    kind = "bookmark"

    @router.get("/pins", response_model=list[Bookmark])
    def list_pins(request: Request):
        return store.list(principal(request), kind)

    @router.post("/pins", response_model=Bookmark)
    def save_pin(body: BookmarkInput, request: Request):
        owner = principal(request)
        if body.eventId is None:
            if catalog.get_venue(body.venueId, SearchFilters()) is None:
                raise Problem(422, "INVALID_VENUE_REF", "The referenced venue is unavailable.", "venueId")
        else:
            row = catalog.get_event(body.eventId)
            if row is None or row.event.venueId != body.venueId:
                raise Problem(422, "INVALID_EVENT_REF", "The event and venue reference do not match.", "eventId")
            for existing in store.list(owner, kind):
                if existing["eventId"] == body.eventId:
                    return existing
        key = json.dumps(["event", body.eventId] if body.eventId else ["venue", body.venueId])
        return store.save(owner, kind, key, body.model_dump())

    @router.delete("/pins/{pin_id}", status_code=204)
    def delete_pin(pin_id: str, request: Request):
        if not store.delete(principal(request), kind, pin_id):
            raise Problem(404, "PIN_NOT_FOUND", "Bookmark not found.")
        return Response(status_code=204)

    return router
