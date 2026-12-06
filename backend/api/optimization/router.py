"""W0 mounts this router once and injects its authenticated principal dependency."""

from typing import Annotated, Callable

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from backend.optimization.jobs import ExpenseVersionChanged, IdempotencyConflict, OptimizationJobs, ResultMissing
from backend.optimization.models import Limits
from backend.optimization.snapshot import InputsExpired
from backend.optimization.wire import JobResponse, SubmitRequest, from_wire_request, to_wire_job


def problem(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "message": message})


def create_router(jobs: OptimizationJobs | Callable[..., OptimizationJobs], principal_dependency: Callable[..., str], *,
                  limits: Limits = Limits()) -> APIRouter:
    router = APIRouter(prefix="/optimization", tags=["optimization"])
    if isinstance(jobs, OptimizationJobs):
        def get_service() -> OptimizationJobs:
            return jobs
    else:
        get_service = jobs

    @router.post("/jobs", response_model=JobResponse, status_code=202)
    def submit(
        request: SubmitRequest,
        principal_id: Annotated[str, Depends(principal_dependency)],
        service: Annotated[OptimizationJobs, Depends(get_service)],
    ):
        try:
            domain_request = from_wire_request(request, limits)
        except ValueError:
            return problem(422, "INVALID_OPTIMIZATION_PLAN", "Check the draft version and locked stop selections.")
        try:
            return to_wire_job(service.submit(principal_id, request.idempotency_key, domain_request))
        except IdempotencyConflict as error:
            return problem(409, "OPTIMIZATION_IDEMPOTENCY_CONFLICT", str(error))
        except ExpenseVersionChanged as error:
            return problem(409, "OPTIMIZATION_EXPENSE_VERSION_CHANGED", str(error))
        except InputsExpired as error:
            return problem(409, error.code, str(error))

    @router.get("/jobs/{job_id}", response_model=JobResponse)
    def get_job(
        job_id: str, principal_id: Annotated[str, Depends(principal_dependency)],
        service: Annotated[OptimizationJobs, Depends(get_service)],
    ):
        try:
            return to_wire_job(service.status(principal_id, job_id))
        except ResultMissing:
            return problem(404, "OPTIMIZATION_JOB_NOT_FOUND", "Optimization job not found.")

    return router
