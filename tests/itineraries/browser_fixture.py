"""Local browser harness serving the W6 router and synthetic fixtures."""

import asyncio
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from backend.api.itineraries import create_router
from synthetic import fixture


root = Path(os.environ["W6_FIXTURE_ASSETS"])
service, assessor, jobs = fixture(root / "routes.db")


@asynccontextmanager
async def lifespan(app):
    async def worker():
        next_job = 0
        while True:
            queued = jobs()
            for job in queued[next_job:]:
                service.assess_job(job)
                next_job += 1
            await asyncio.sleep(.1)

    task = asyncio.create_task(worker())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(lifespan=lifespan)
app.include_router(create_router(service), prefix="/api")


@app.middleware("http")
async def principal(request, call_next):
    request.state.principal_id = "synthetic-owner"
    return await call_next(request)


@app.get("/")
def index():
    return FileResponse(root / "index.html")


@app.get("/fixture.js")
def script():
    return FileResponse(root / "fixture.js", media_type="text/javascript")


@app.get("/fixture.css")
def styles():
    return FileResponse(root / "fixture.css", media_type="text/css")


@app.post("/synthetic/relocate")
def relocate():
    assessor.events["synthetic-a"].update(version=2, venueId="synthetic-remote")
    return service.catalog_change({"dedupeId": "synthetic-relocation", "eventId": "synthetic-a"})
