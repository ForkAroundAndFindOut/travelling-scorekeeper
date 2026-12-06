import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .auth import auth_router, authenticated
from .config import Settings

FIXTURES = Path(__file__).resolve().parents[2] / "contracts" / "v1" / "fixtures.json"
PUBLIC_PATHS = {"/healthz", "/readyz", "/session"}


def create_app(settings: Settings | None = None, *, routers: tuple[APIRouter, ...] = (),
               register_domains: bool = False) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = None
    if settings.database_url:
        from sqlalchemy import create_engine

        engine = create_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)

    services = None
    if register_domains:
        from .domain_routes import runtime_services

        services = runtime_services(settings, engine)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        try:
            if services and services.startup:
                services.startup()
            yield
        finally:
            if engine is not None:
                engine.dispose()

    application = FastAPI(title="Travelling Scorekeeper", version="0.1.0", lifespan=lifespan,
                          docs_url=None, redoc_url=None, openapi_url=None)
    application.state.settings = settings
    application.state.engine = engine

    @application.middleware("http")
    async def private_request(request: Request, call_next):
        if request.url.path not in PUBLIC_PATHS and not authenticated(request, settings):
            return JSONResponse({"code": "SIGN_IN_REQUIRED", "message": "Sign in to continue"},
                                status_code=401, headers={"Cache-Control": "no-store"})
        request.state.principal_id = settings.owner_id
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @application.exception_handler(HTTPException)
    async def http_error(_request: Request, error: HTTPException):
        problem = error.detail if isinstance(error.detail, dict) else {
            "code": "HTTP_ERROR", "message": str(error.detail),
        }
        return JSONResponse(problem, status_code=error.status_code, headers=error.headers)

    @application.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, error: RequestValidationError):
        return JSONResponse({
            "code": "INVALID_REQUEST", "message": "Check the request fields",
            "details": {"fields": [list(item["loc"]) for item in error.errors()]},
        }, status_code=422)

    @application.get("/healthz")
    def health():
        return {"status": "ok"}

    @application.get("/readyz")
    def ready(request: Request):
        engine = request.app.state.engine
        if engine is None:
            return {"status": "ready", "mode": settings.mode, "database": "disabled"}
        from sqlalchemy import text
        from sqlalchemy.exc import SQLAlchemyError

        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError:
            return JSONResponse({"status": "unavailable", "database": "unreachable"}, status_code=503)
        return {"status": "ready", "mode": settings.mode, "database": "reachable"}

    if settings.mode == "fixture":
        @application.get("/fixtures/v1")
        def fixture_pack():
            return json.loads(FIXTURES.read_text(encoding="utf-8"))

    application.include_router(auth_router(settings))
    if services:
        for router in services.routers:
            application.include_router(router)
    for router in routers:
        application.include_router(router)
    return application


app = create_app(register_domains=True)
