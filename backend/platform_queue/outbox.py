from collections.abc import Callable, Mapping
from typing import Any

from sqlalchemy import Connection, func, select, update
from sqlalchemy.dialects.postgresql import insert

from .records import IdempotencyConflict, OutboxNotice, payload_fingerprint
from .schema import notices


NoticeHandler = Callable[[Connection, OutboxNotice], None]
_NOTICE_COLUMNS = tuple(column for column in notices.c if column.name != "payload_fingerprint")


def record_notice(
    connection: Connection, *, topic: str, dedupe_id: str, payload: dict[str, Any],
) -> OutboxNotice:
    """Record a stable notice in the caller's transaction."""
    if not topic or not dedupe_id:
        raise ValueError("Notice topic and dedupe ID must be non-empty")
    fingerprint = payload_fingerprint(payload)
    created = connection.execute(
        insert(notices)
        .values(topic=topic, dedupe_id=dedupe_id, payload=payload,
                payload_fingerprint=fingerprint, created_at=func.clock_timestamp())
        .on_conflict_do_nothing(index_elements=[notices.c.topic, notices.c.dedupe_id])
        .returning(*_NOTICE_COLUMNS)
    ).mappings().one_or_none()
    if created is not None:
        return OutboxNotice(**created)

    existing = connection.execute(select(*_NOTICE_COLUMNS, notices.c.payload_fingerprint).where(
        notices.c.topic == topic, notices.c.dedupe_id == dedupe_id,
    )).mappings().one()
    row = dict(existing)
    if row.pop("payload_fingerprint") != fingerprint:
        raise IdempotencyConflict("Notice dedupe ID already belongs to another payload")
    return OutboxNotice(**row)


def dispatch_notice(connection: Connection, handlers: Mapping[str, NoticeHandler]) -> OutboxNotice | None:
    """Pass one pending notice to its SQL handler and mark it delivered in the same transaction."""
    if not handlers:
        return None
    row = connection.execute(select(*_NOTICE_COLUMNS).where(
        notices.c.delivered_at.is_(None), notices.c.topic.in_(tuple(handlers)),
    ).order_by(notices.c.created_at, notices.c.topic, notices.c.dedupe_id)
        .limit(1).with_for_update(skip_locked=True)).mappings().one_or_none()
    if row is None:
        return None

    notice = OutboxNotice(**row)
    handlers[notice.topic](connection, notice)
    delivered = connection.execute(update(notices).where(
        notices.c.topic == notice.topic, notices.c.dedupe_id == notice.dedupe_id,
    ).values(delivered_at=func.clock_timestamp()).returning(*_NOTICE_COLUMNS)).mappings().one()
    return OutboxNotice(**delivered)
