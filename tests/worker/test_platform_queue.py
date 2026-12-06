from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import logging
import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select, text, update

from backend.platform_queue import (
    IdempotencyConflict,
    JobFailure,
    JobOutcome,
    LeaseLost,
    claim_job,
    complete_job,
    dispatch_notice,
    enqueue_job,
    fail_job,
    get_job,
    record_notice,
    renew_lease,
    run_once,
)
from backend.platform_queue.records import payload_fingerprint
from backend.platform_queue.schema import jobs, notices


@pytest.fixture
def engine():
    url = os.environ.get("QUEUE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set QUEUE_TEST_DATABASE_URL to a disposable PostgreSQL test database")
    schema_name = "queue_test_" + uuid4().hex
    db = create_engine(
        url,
        connect_args={"options": f"-csearch_path={schema_name} -ctimezone=UTC -clock_timeout=3000"},
        hide_parameters=True,
    )
    migration = Path(__file__).resolve().parents[2] / "backend" / "platform_queue" / "migration.sql"
    with db.begin() as connection:
        connection.exec_driver_sql(f"CREATE SCHEMA {schema_name}")
    try:
        with db.begin() as connection:
            for statement in migration.read_text(encoding="utf-8").split(";"):
                if statement.strip():
                    connection.exec_driver_sql(statement)
        yield db
    finally:
        try:
            with db.begin() as connection:
                connection.exec_driver_sql(f"DROP SCHEMA {schema_name} CASCADE")
        finally:
            db.dispose()


def _enqueue(connection, *, key="single", principal="owner", kind="test", payload=None, attempts=3):
    return enqueue_job(
        connection, principal_id=principal, kind=kind, idempotency_key=key,
        payload={} if payload is None else payload, max_attempts=attempts,
    )


def _get(connection, job):
    return get_job(connection, principal_id=job.principal_id, job_id=job.id)


def _expire(connection, lease):
    connection.execute(update(jobs).where(jobs.c.id == lease.job.id).values(
        lease_expires_at=func.clock_timestamp() - timedelta(seconds=1),
    ))


def test_fingerprint_uses_json_content():
    assert payload_fingerprint({"a": "é", "b": 2}) == payload_fingerprint({"b": 2, "a": "é"})
    assert payload_fingerprint({"a": [1, 2]}) != payload_fingerprint({"a": [2, 1]})
    with pytest.raises(ValueError):
        payload_fingerprint({"count": float("nan")})


def test_enqueue_is_principal_and_kind_scoped(engine):
    with engine.begin() as connection:
        own = _enqueue(connection, payload={"a": 1, "b": False})
        assert _enqueue(connection, payload={"b": False, "a": 1}) == own
        with pytest.raises(IdempotencyConflict):
            _enqueue(connection, payload={"a": 2, "b": False})
        assert _enqueue(connection, principal="other").id != own.id
        assert _enqueue(connection, kind="other").id != own.id
        assert get_job(connection, principal_id="other", job_id=own.id) is None
        assert get_job(connection, principal_id="owner", job_id="invalid") is None


def test_concurrent_replay_returns_original_job(engine):
    def duplicate():
        with engine.begin() as connection:
            return _enqueue(connection)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with engine.begin() as connection:
            job = _enqueue(connection)
            replay = pool.submit(duplicate)
        assert replay.result(timeout=5) == job


def test_claim_skips_locked_rows(engine):
    with engine.begin() as connection:
        first = _enqueue(connection, key="first")
        second = _enqueue(connection, key="second")
    with engine.begin() as first_connection:
        assert claim_job(first_connection).job.id == first.id
        with engine.begin() as second_connection:
            assert claim_job(second_connection).job.id == second.id


def test_expired_lease_is_fenced_and_final_expiry_is_terminal(engine):
    with engine.begin() as connection:
        job = _enqueue(connection, attempts=2)
        first = claim_job(connection)
        assert first.job.id == job.id
        renewed = renew_lease(connection, first, lease_seconds=90)
        assert renewed.job.lease_expires_at > first.job.lease_expires_at
        _expire(connection, first)
        with pytest.raises(LeaseLost):
            complete_job(connection, first, result={})
        second = claim_job(connection)
        assert second.job.attempts == 2
        assert second.token != first.token
        with pytest.raises(LeaseLost):
            fail_job(connection, first, error_code="late_failure")
        with pytest.raises(LeaseLost):
            renew_lease(connection, first)
        _expire(connection, second)
        assert claim_job(connection) is None
        failed = _get(connection, job)
        assert (failed.status, failed.error_code, failed.attempts) == ("failed", "lease_expired", 2)


def test_failure_delay_and_attempt_limit(engine):
    with engine.begin() as connection:
        job = _enqueue(connection, attempts=2)
        initial = claim_job(connection)
        retried = fail_job(connection, initial, error_code="transient", retry_delay_seconds=60)
        assert retried.status == "queued"
        assert claim_job(connection) is None
        connection.execute(update(jobs).where(jobs.c.id == job.id).values(available_at=func.clock_timestamp()))
        final = claim_job(connection)
        assert fail_job(connection, final, error_code="repeat_failure").status == "failed"
        assert claim_job(connection) is None


def test_outbox_dedupes_and_rolls_back_consumer_effects_with_ack(engine):
    def record_change(connection, payload):
        return record_notice(connection, topic="catalog.change", dedupe_id="stable-change", payload=payload)

    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE received (dedupe_id text PRIMARY KEY)"))
        notice = record_change(connection, {"catalogRevision": 2})
        assert record_change(connection, {"catalogRevision": 2}) == notice
        with pytest.raises(IdempotencyConflict):
            record_change(connection, {"catalogRevision": 3})

    def consume(connection, notice):
        connection.execute(text("INSERT INTO received VALUES (:dedupe_id)"), {"dedupe_id": notice.dedupe_id})

    def broken_consumer(connection, notice):
        consume(connection, notice)
        raise RuntimeError("roll back")

    with pytest.raises(RuntimeError), engine.begin() as connection:
        dispatch_notice(connection, {notice.topic: broken_consumer})
    with engine.begin() as connection:
        assert connection.execute(text("SELECT * FROM received")).all() == []
        assert dispatch_notice(connection, {notice.topic: consume}).delivered_at is not None
        assert dispatch_notice(connection, {notice.topic: consume}) is None


def test_runner_publishes_result_and_notice_atomically(engine, caplog):
    with engine.begin() as connection:
        job = _enqueue(connection, payload={"origin": "private-origin"})

    def publish(connection):
        record_notice(connection, topic="test", dedupe_id=job.id, payload={"jobId": job.id})

    def broken_publish(connection):
        publish(connection)
        raise RuntimeError("private-exception-message")

    with caplog.at_level(logging.INFO, logger="backend.platform_queue.runner"):
        assert run_once(engine, {"test": lambda lease: JobOutcome({"value": 1}, broken_publish)})
    assert "private-origin" not in caplog.text
    assert "private-exception-message" not in caplog.text
    assert "handler_error" in caplog.text
    with engine.begin() as connection:
        queued = _get(connection, job)
        assert queued.status == "queued" and queued.result is None
        assert connection.execute(select(notices)).first() is None
    assert run_once(engine, {"test": lambda lease: JobOutcome({"value": 2}, publish)})
    with engine.begin() as connection:
        completed = _get(connection, job)
        assert completed.status == "completed" and completed.result == {"value": 2}
        assert connection.execute(select(notices.c.dedupe_id)).scalar_one() == job.id


def test_runner_cannot_publish_with_lost_lease_and_reports_terminal_failure(engine):
    with engine.begin() as connection:
        job = _enqueue(connection)

    def should_not_publish(connection):
        record_notice(connection, topic="test", dedupe_id=job.id, payload={})

    def stale_handler(lease):
        with engine.begin() as connection:
            _expire(connection, lease)
        return JobOutcome({}, should_not_publish)

    assert run_once(engine, {"test": stale_handler})
    with engine.begin() as connection:
        assert connection.execute(select(notices)).first() is None

    def permanent_failure(lease):
        raise JobFailure("inputs_expired", retryable=False)

    assert run_once(engine, {"test": permanent_failure})
    with engine.begin() as connection:
        failed = _get(connection, job)
        assert (failed.status, failed.error_code, failed.attempts) == ("failed", "inputs_expired", 2)
    assert not run_once(engine, {"test": permanent_failure})
