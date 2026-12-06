from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
from typing import Any


class IdempotencyConflict(ValueError):
    """An idempotency key was reused for a different payload."""


class LeaseLost(RuntimeError):
    """The corresponding claim expired or another attempt owns the job."""


@dataclass(frozen=True)
class Job:
    id: str
    principal_id: str = field(repr=False)
    kind: str
    idempotency_key: str = field(repr=False)
    payload: dict[str, Any] = field(repr=False)
    status: str
    attempts: int
    max_attempts: int
    available_at: datetime
    lease_expires_at: datetime | None
    result: dict[str, Any] | None = field(repr=False)
    error_code: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class JobLease:
    job: Job
    token: str = field(repr=False)


@dataclass(frozen=True)
class OutboxNotice:
    topic: str
    dedupe_id: str = field(repr=False)
    payload: dict[str, Any] = field(repr=False)
    created_at: datetime
    delivered_at: datetime | None


def payload_fingerprint(payload: dict[str, Any]) -> str:
    if not isinstance(payload, dict):
        raise ValueError("Payload must be a JSON object")
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(serialized.encode("ascii")).hexdigest()
