from collections.abc import Collection
from datetime import timedelta
import re
from typing import Any
from uuid import uuid4

from sqlalchemy import Connection, and_, case, func, or_, select, update

from .jobs import _JOB_COLUMNS
from .records import Job, JobLease, LeaseLost
from .schema import jobs


DEFAULT_LEASE_SECONDS = 60
LEASE_EXPIRED = "lease_expired"
_ERROR_CODE = re.compile(r"[a-zA-Z][a-zA-Z0-9_.-]{0,79}")


def claim_job(
    connection: Connection,
    *,
    kinds: Collection[str] | None = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> JobLease | None:
    """Take the next ready row or reclaim an expired claim with a new token."""
    duration = _duration(lease_seconds, minimum=1)
    scope = () if kinds is None else (jobs.c.kind.in_(tuple(kinds)),)
    now = func.clock_timestamp()
    expired = and_(jobs.c.status == "running", jobs.c.lease_expires_at <= now)
    exhausted = select(jobs.c.id).where(
        *scope, expired, jobs.c.attempts == jobs.c.max_attempts,
    ).order_by(jobs.c.lease_expires_at, jobs.c.id).limit(100).with_for_update(skip_locked=True).cte()
    connection.execute(update(jobs).where(jobs.c.id == exhausted.c.id).values(
        status="failed", lease_token=None, lease_expires_at=None,
        error_code=LEASE_EXPIRED, updated_at=now,
    ))

    queued = and_(jobs.c.status == "queued", jobs.c.available_at <= now)
    ready_at = case((jobs.c.status == "running", jobs.c.lease_expires_at), else_=jobs.c.available_at)
    candidate = select(jobs.c.id).where(
        *scope, or_(queued, expired), jobs.c.attempts < jobs.c.max_attempts,
    ).order_by(ready_at, jobs.c.created_at, jobs.c.id).limit(1).with_for_update(skip_locked=True).cte()
    token = str(uuid4())
    row = connection.execute(update(jobs).where(jobs.c.id == candidate.c.id).values(
        status="running", lease_token=token, lease_expires_at=now + duration,
        attempts=jobs.c.attempts + 1, updated_at=now,
        error_code=case((jobs.c.status == "running", LEASE_EXPIRED), else_=jobs.c.error_code),
    ).returning(*_JOB_COLUMNS)).mappings().one_or_none()
    return JobLease(Job(**row), token) if row is not None else None


def renew_lease(
    connection: Connection, lease: JobLease, *, lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> JobLease:
    """Extend an active claim from the current database time."""
    duration = _duration(lease_seconds, minimum=1)
    job = _update_lease(connection, lease, lease_expires_at=func.clock_timestamp() + duration)
    return JobLease(job, lease.token)


def complete_job(connection: Connection, lease: JobLease, *, result: dict[str, Any]) -> Job:
    if not isinstance(result, dict):
        raise ValueError("Result must be a JSON object")
    return _update_lease(
        connection, lease, status="completed", lease_token=None, lease_expires_at=None,
        result=result, error_code=None,
    )


def fail_job(
    connection: Connection,
    lease: JobLease,
    *,
    error_code: str,
    retryable: bool = True,
    retry_delay_seconds: int = 0,
) -> Job:
    """Requeue a retryable failure with budget left, or persist terminal failure."""
    if not _ERROR_CODE.fullmatch(error_code):
        raise ValueError("Expected a stable error code")
    delay = _duration(retry_delay_seconds, minimum=0)
    will_retry = and_(retryable, jobs.c.attempts < jobs.c.max_attempts)
    return _update_lease(
        connection, lease, status=case((will_retry, "queued"), else_="failed"),
        lease_token=None, lease_expires_at=None, error_code=error_code,
        available_at=case((will_retry, func.clock_timestamp() + delay), else_=jobs.c.available_at),
    )


def _duration(seconds: int, *, minimum: int) -> timedelta:
    if not isinstance(seconds, int) or isinstance(seconds, bool) or seconds < minimum:
        raise ValueError(f"Expected whole seconds greater than or equal to {minimum}")
    return timedelta(seconds=seconds)


def _update_lease(connection: Connection, lease: JobLease, **values: Any) -> Job:
    matches = (jobs.c.id == lease.job.id, jobs.c.lease_token == lease.token)
    # Check time after acquiring the lock, including if another transaction held it.
    locked = connection.execute(select(jobs.c.id).where(*matches).with_for_update()).scalar_one_or_none()
    if locked is None:
        raise LeaseLost("Job lease is no longer active")

    now = func.clock_timestamp()
    row = connection.execute(update(jobs).where(
        *matches, jobs.c.lease_expires_at > now,
    ).values(updated_at=now, **values).returning(*_JOB_COLUMNS)).mappings().one_or_none()
    if row is None:
        raise LeaseLost("Job lease is no longer active")
    return Job(**row)
