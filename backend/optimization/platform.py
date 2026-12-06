"""Composition adapters for W0's PostgreSQL queue and leased worker."""

from collections.abc import Callable

from sqlalchemy import Connection, Engine, select

from backend.platform_queue import (
    IdempotencyConflict as QueueConflict, Job, JobFailure, JobHandler, JobLease, enqueue_job, get_job,
)
from backend.platform_queue.schema import jobs as table

from .jobs import JOB_KIND, Record, Submission, create_job_handler
from .models import Comparison, Versions
from .ports import Feasibility, Pricing
from .snapshot import InputsExpired


def _record(job: Job | None) -> Record | None:
    if job is None or job.kind != JOB_KIND:
        return None
    return Record(id=job.id, status=job.status, submission=Submission.model_validate(job.payload),
                  comparison=Comparison.model_validate(job.result) if job.result is not None else None,
                  failure_code=job.error_code)


def _find(connection: Connection, principal_id: str, idempotency_key: str) -> Job | None:
    job_id = connection.execute(select(table.c.id).where(
        table.c.principal_id == principal_id,
        table.c.kind == JOB_KIND,
        table.c.idempotency_key == idempotency_key,
    )).scalar_one_or_none()
    return get_job(connection, principal_id=principal_id, job_id=job_id) if job_id is not None else None


class PlatformQueue:
    def __init__(self, engine: Engine, *, max_attempts: int = 3):
        self.engine = engine
        self.max_attempts = max_attempts

    def find(self, principal_id: str, idempotency_key: str) -> Record | None:
        with self.engine.connect() as connection:
            return _record(_find(connection, principal_id, idempotency_key))

    def enqueue(self, principal_id: str, idempotency_key: str, submission: Submission) -> Record:
        with self.engine.begin() as connection:
            try:
                job = enqueue_job(
                    connection, principal_id=principal_id, kind=JOB_KIND, idempotency_key=idempotency_key,
                    payload=submission.model_dump(mode="json", by_alias=True), max_attempts=self.max_attempts,
                )
            except QueueConflict:
                # Concurrent captures may pin different clocks. The service compares the original request digest.
                job = _find(connection, principal_id, idempotency_key)
                if job is None:
                    raise
            record = _record(job)
            assert record is not None
            return record

    def get(self, principal_id: str, job_id: str) -> Record | None:
        with self.engine.connect() as connection:
            return _record(get_job(connection, principal_id=principal_id, job_id=job_id))


def create_platform_handler(
    feasibility: Feasibility, pricing: Pricing, supports: Callable[[Versions], bool],
) -> JobHandler:
    handler = create_job_handler(feasibility, pricing, supports)

    def run(lease: JobLease) -> dict:
        try:
            return handler(lease)
        except InputsExpired as error:
            raise JobFailure(error.code, retryable=False) from error

    return run
