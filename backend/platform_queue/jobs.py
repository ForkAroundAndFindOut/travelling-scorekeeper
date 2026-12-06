from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, func, select
from sqlalchemy.dialects.postgresql import insert

from .records import IdempotencyConflict, Job, payload_fingerprint
from .schema import jobs


DEFAULT_MAX_ATTEMPTS = 3
_JOB_COLUMNS = tuple(
    column for column in jobs.c if column.name not in {"payload_fingerprint", "lease_token"}
)


def enqueue_job(
    connection: Connection,
    *,
    principal_id: str,
    kind: str,
    idempotency_key: str,
    payload: dict[str, Any],
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> Job:
    """Create a job or return the existing job for the same scoped request."""
    if not principal_id or not kind or not idempotency_key:
        raise ValueError("Principal, kind and idempotency key must be non-empty")
    if not isinstance(max_attempts, int) or isinstance(max_attempts, bool) or max_attempts < 1:
        raise ValueError("Maximum attempts must be a positive integer")

    fingerprint = payload_fingerprint(payload)
    created = connection.execute(
        insert(jobs)
        .values(
            id=str(uuid4()), principal_id=principal_id, kind=kind,
            idempotency_key=idempotency_key, payload=payload, payload_fingerprint=fingerprint,
            status="queued", attempts=0, max_attempts=max_attempts,
            available_at=func.clock_timestamp(), created_at=func.clock_timestamp(),
            updated_at=func.clock_timestamp(),
        )
        .on_conflict_do_nothing(index_elements=[jobs.c.principal_id, jobs.c.kind, jobs.c.idempotency_key])
        .returning(*_JOB_COLUMNS)
    ).mappings().one_or_none()
    if created is not None:
        return Job(**created)

    existing = connection.execute(
        select(*_JOB_COLUMNS, jobs.c.payload_fingerprint).where(
            jobs.c.principal_id == principal_id,
            jobs.c.kind == kind,
            jobs.c.idempotency_key == idempotency_key,
        )
    ).mappings().one()
    row = dict(existing)
    if row.pop("payload_fingerprint") != fingerprint:
        raise IdempotencyConflict("Job key already belongs to another payload")
    return Job(**row)


def get_job(connection: Connection, *, principal_id: str, job_id: str) -> Job | None:
    """Fetch a job for its owner. Invalid and unknown IDs both miss."""
    try:
        job_id = str(UUID(job_id))
    except ValueError:
        return None
    row = connection.execute(
        select(*_JOB_COLUMNS).where(jobs.c.id == job_id, jobs.c.principal_id == principal_id)
    ).mappings().one_or_none()
    return Job(**row) if row is not None else None
