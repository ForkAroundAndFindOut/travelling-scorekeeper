"""FastAPI mount for the W6 editor. W0 provides the authenticated principal."""

from typing import Annotated, Literal

from fastapi import APIRouter, Header, Request, Response
from fastapi.routing import APIRoute
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, StrictInt
from starlette.responses import JSONResponse

from backend.exports.itinerary import CONTENT_TYPES, serialize, untimed_windows
from backend.itineraries.model import Json, Problem
from backend.itineraries.service import Itineraries
from backend.itineraries.wire import draft_fields, review_fields


class PrivateRoute(APIRoute):
    def get_route_handler(self):
        inner = super().get_route_handler()

        async def handle(request: Request):
            try:
                response = await inner(request)
            except Problem as exc:
                response = JSONResponse(status_code=exc.status, content=exc.body)
            response.headers["Cache-Control"] = "private, no-store"
            return response

        return handle


class RequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Create(RequestBody):
    title: str = Field("Untitled route", validation_alias=AliasChoices("name", "title"))
    plan: Json = Field(default_factory=dict, validation_alias=AliasChoices("input", "plan"))
    idempotencyKey: str | None = None


class Versioned(RequestBody):
    expectedDraftVersion: Annotated[StrictInt, Field(ge=1)]
    idempotencyKey: str | None = None


class Patch(Versioned):
    title: str | None = Field(None, validation_alias=AliasChoices("name", "title"))
    plan: Json | None = Field(None, validation_alias=AliasChoices("input", "plan"))


class Expense(Versioned):
    expense: Json


class Improve(Versioned):
    action: Literal["improve", "find_more", "explore"] = "improve"


class Approve(Versioned):
    reviewToken: str


class Preview(RequestBody):
    jobId: str = Field(min_length=1)
    resultId: str = Field(min_length=1)
    targetDraftId: str | None = Field(default=None, min_length=1)
    expectedDraftVersion: Annotated[StrictInt, Field(ge=1)] | None = None


class Adopt(Preview):
    previewFingerprint: str = Field(min_length=1)
    idempotencyKey: str = Field(min_length=1, max_length=200)


IdempotencyHeader = Annotated[str | None, Header(alias="Idempotency-Key")]


def _key(header: str | None, value: str | None) -> str | None:
    if header is not None and value is not None and header != value:
        raise Problem(422, "INVALID_IDEMPOTENCY_KEY", "Use the same idempotency key in the request and header.")
    return header if header is not None else value


def _principal(request: Request) -> str:
    value = getattr(request.state, "principal_id", None)
    if not isinstance(value, str) or not value.strip():
        raise Problem(401, "AUTHENTICATION_REQUIRED", "Sign in to access your routes.")
    return value


def create_router(service: Itineraries) -> APIRouter:
    router = APIRouter(prefix="/itineraries", tags=["itineraries"], route_class=PrivateRoute)

    @router.get("")
    def library(request: Request, limit: int = 30, cursor: str | None = None):
        return service.library(_principal(request), limit, cursor)

    @router.post("", status_code=201)
    def create(request: Request, body: Create, key: IdempotencyHeader = None):
        data = body.model_dump(exclude={"idempotencyKey"})
        return draft_fields(service.create(_principal(request), data, _key(key, body.idempotencyKey)))

    @router.post("/adopt/preview")
    def preview(request: Request, body: Preview):
        return service.adopt_preview(_principal(request), body.model_dump())

    @router.post("/adopt")
    def adopt(request: Request, body: Adopt):
        return draft_fields(service.adopt(_principal(request), body.model_dump()))

    @router.get("/{draft_id}")
    def read(request: Request, draft_id: str):
        return draft_fields(service.get(_principal(request), draft_id))

    @router.patch("/{draft_id}")
    def patch(request: Request, draft_id: str, body: Patch, key: IdempotencyHeader = None):
        changes = body.model_dump(exclude={"expectedDraftVersion", "idempotencyKey"}, exclude_unset=True)
        return draft_fields(service.patch(_principal(request), draft_id, body.expectedDraftVersion, changes,
                                          _key(key, body.idempotencyKey)))

    @router.post("/{draft_id}/validate", status_code=202)
    def validate(request: Request, draft_id: str, body: Versioned, key: IdempotencyHeader = None):
        job = service.request_validation(_principal(request), draft_id, body.expectedDraftVersion,
                                         _key(key, body.idempotencyKey))
        return {"status": "pending", "revision": job["revision"], "generation": job["generation"]}

    @router.post("/{draft_id}/improve", status_code=202)
    def improve(request: Request, draft_id: str, body: Improve, key: IdempotencyHeader = None):
        return service.improve(_principal(request), draft_id, body.expectedDraftVersion, body.action,
                               _key(key, body.idempotencyKey))

    @router.post("/{draft_id}/expenses")
    def expense(request: Request, draft_id: str, body: Expense, key: IdempotencyHeader = None):
        return draft_fields(service.expense(_principal(request), draft_id, body.expectedDraftVersion, body.expense,
                                            _key(key, body.idempotencyKey)))

    @router.get("/{draft_id}/revisions")
    def revisions(request: Request, draft_id: str):
        return {"items": service.revisions(_principal(request), draft_id)}

    @router.get("/{draft_id}/revisions/{revision}")
    def review(request: Request, draft_id: str, revision: int):
        result = service.get(_principal(request), draft_id, revision)
        return {**review_fields(result), "untimedWorkCount": untimed_windows(result)}

    @router.post("/{draft_id}/approve")
    def approve(request: Request, draft_id: str, body: Approve, key: IdempotencyHeader = None):
        return draft_fields(service.approve(_principal(request), draft_id, body.expectedDraftVersion, body.reviewToken,
                                            _key(key, body.idempotencyKey)))

    @router.get("/{draft_id}/export")
    def export(request: Request, draft_id: str, format: Literal["csv", "html", "ics"],
               revision: int, reviewToken: str):
        view = service.reviewed_export(_principal(request), draft_id, revision, reviewToken)
        return Response(serialize(view, format), media_type=CONTENT_TYPES[format], headers={
            "Content-Disposition": f'attachment; filename="itinerary-r{view["version"]}.{format}"',
            "X-Content-Type-Options": "nosniff",
        })

    return router
