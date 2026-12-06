"""Optional integration with a disposable PostgreSQL schema and the W0 worker."""

from datetime import timedelta
import os
from pathlib import Path
from uuid import uuid4

import pytest

sql = pytest.importorskip("sqlalchemy")

from backend.optimization.jobs import JOB_KIND, OptimizationJobs, Submission
from backend.optimization.platform import PlatformQueue, create_platform_handler
from backend.optimization.snapshot import InputsExpired, fingerprint
from backend.platform_queue import LeaseLost, claim_job, complete_job, run_once
from backend.platform_queue.schema import jobs

from tests.optimization.synthetic import SyntheticFeasibility, SyntheticPricing, SyntheticRoads, vector
from test_jobs import SyntheticCatalog


@pytest.fixture()
def database():
    url = os.environ.get("W8_QUEUE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("W8_QUEUE_TEST_DATABASE_URL is unset")
    schema = "w8_queue_" + uuid4().hex
    admin = sql.create_engine(url, hide_parameters=True)
    with admin.begin() as connection:
        connection.execute(sql.schema.CreateSchema(schema))
    engine = sql.create_engine(url, hide_parameters=True, connect_args={"options": f"-csearch_path={schema}"})
    try:
        migration = Path(__file__).resolve().parents[2] / "backend" / "platform_queue" / "migration.sql"
        with engine.begin() as connection:
            for statement in migration.read_text(encoding="utf-8").split(";"):
                if statement.strip():
                    connection.exec_driver_sql(statement)
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(sql.schema.DropSchema(schema, cascade=True))
        admin.dispose()


def test_native_queue_reclaims_expired_worker_and_publishes_frozen_response(database):
    request, inputs = vector()
    source = SyntheticCatalog(inputs)
    queue = PlatformQueue(database)
    service = OptimizationJobs(queue, source, SyntheticRoads(), SyntheticFeasibility())
    first = service.submit("fixture-owner", "idempotent-key", request)
    assert first.status == "queued"
    assert queue.find("another-owner", "idempotent-key") is None
    with database.begin() as connection:
        stale = claim_job(connection, kinds=[JOB_KIND], lease_seconds=60)
        connection.execute(jobs.update().where(jobs.c.id == first.id).values(
            lease_expires_at=sql.func.clock_timestamp() - timedelta(seconds=1)
        ))
    first_candidate, *other_candidates = inputs.candidates
    moved = first_candidate.model_copy(update={
        "venue": first_candidate.venue.model_copy(update={
            "coordinate_version": 2,
            "point": first_candidate.venue.point.model_copy(update={"latitude": first_candidate.venue.point.latitude + 0.5}),
        }),
        "event_revision": 2,
    })
    changed = inputs.model_copy(update={
        "candidates": (moved, *other_candidates), "as_of": inputs.as_of + timedelta(seconds=60),
        "versions": inputs.versions.model_copy(update={"profile_version": "synthetic-profile-2"}),
    })
    source.inputs = changed
    assert service.submit("fixture-owner", "idempotent-key", request).id == first.id
    held = queue.get("fixture-owner", first.id).submission
    other_manifest = held.manifest.model_copy(update={"inputs": changed})
    other_capture = Submission(request_fingerprint=held.request_fingerprint, snapshot_id=fingerprint(other_manifest),
                               manifest=other_manifest)
    assert queue.enqueue("fixture-owner", "idempotent-key", other_capture).submission == held
    handler = create_platform_handler(SyntheticFeasibility(), SyntheticPricing(), lambda _: True)
    assert run_once(database, {JOB_KIND: handler})
    finished = service.status("fixture-owner", first.id)
    assert finished.status == "completed"
    assert finished.comparison.feasible_routes_found == 10
    assert finished.snapshot_id == first.snapshot_id
    assert len(source.calls) == 1
    with pytest.raises(LeaseLost), database.begin() as connection:
        complete_job(connection, stale, result={})


def test_native_queue_records_version_expiry_without_retry(database):
    request, inputs = vector()
    queue = PlatformQueue(database)
    service = OptimizationJobs(queue, SyntheticCatalog(inputs), SyntheticRoads(), SyntheticFeasibility())
    job = service.submit("fixture-owner", "expired", request)
    handler = create_platform_handler(SyntheticFeasibility(), SyntheticPricing(), lambda _: False)
    assert run_once(database, {JOB_KIND: handler})
    assert not run_once(database, {JOB_KIND: handler})
    observed = service.status("fixture-owner", job.id)
    assert observed.status == "failed" and observed.failure_code == InputsExpired.code
