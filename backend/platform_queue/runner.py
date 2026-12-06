from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
import logging
from typing import Any

from sqlalchemy import Connection, Engine

from .leases import DEFAULT_LEASE_SECONDS, _ERROR_CODE, _duration, claim_job, complete_job, fail_job
from .records import JobLease, LeaseLost


logger = logging.getLogger(__name__)


class JobFailure(Exception):
    """A handler's failure with a stable status code for storage and logging."""

    def __init__(self, error_code: str, *, retryable: bool = True, retry_delay_seconds: int = 0):
        if not _ERROR_CODE.fullmatch(error_code):
            raise ValueError("Expected a stable error code")
        _duration(retry_delay_seconds, minimum=0)
        super().__init__(error_code)
        self.error_code = error_code
        self.retryable = retryable
        self.retry_delay_seconds = retry_delay_seconds


@dataclass(frozen=True)
class JobOutcome:
    result: dict[str, Any] = field(repr=False)
    publish: Callable[[Connection], None] | None = field(default=None, repr=False)


JobHandler = Callable[[JobLease], dict[str, Any] | JobOutcome]


def run_once(
    engine: Engine,
    handlers: Mapping[str, JobHandler],
    *,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> bool:
    """Claim and execute at most one registered job."""
    with engine.begin() as connection:
        lease = claim_job(connection, kinds=handlers.keys(), lease_seconds=lease_seconds)
    if lease is None:
        return False

    logger.info("Job claimed id=%s kind=%s attempt=%s", lease.job.id, lease.job.kind, lease.job.attempts)
    try:
        handled = handlers[lease.job.kind](lease)
        outcome = handled if isinstance(handled, JobOutcome) else JobOutcome(handled)
        with engine.begin() as connection:
            complete_job(connection, lease, result=outcome.result)
            if outcome.publish is not None:
                outcome.publish(connection)
    except LeaseLost:
        logger.info("Job lease lost id=%s attempt=%s", lease.job.id, lease.job.attempts)
    except Exception as error:
        failure = error if isinstance(error, JobFailure) else JobFailure("handler_error")
        try:
            with engine.begin() as connection:
                job = fail_job(
                    connection, lease, error_code=failure.error_code,
                    retryable=failure.retryable, retry_delay_seconds=failure.retry_delay_seconds,
                )
        except LeaseLost:
            logger.info("Job lease lost id=%s attempt=%s", lease.job.id, lease.job.attempts)
        else:
            logger.warning("Job attempt failed id=%s attempt=%s status=%s code=%s",
                           job.id, job.attempts, job.status, job.error_code)
    else:
        logger.info("Job completed id=%s attempt=%s", lease.job.id, lease.job.attempts)
    return True
