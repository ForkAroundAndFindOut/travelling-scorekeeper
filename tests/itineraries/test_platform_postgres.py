"""Optional local joined test with W0's SQLAlchemy queue and a disposable database."""

import os
from pathlib import Path
from uuid import uuid4

import pytest

from backend.itineraries.platform import (
    ASSESSMENT_KIND, CATALOG_TOPIC, FINANCE_TOPIC, assessment_handler, catalog_handler, create_service, finance_handler,
)
from backend.itineraries.repository import DDL
from synthetic import SyntheticAssessor, sample_plan


@pytest.mark.skipif(not os.environ.get("W6_TEST_POSTGRES_URL"), reason="requires an explicitly configured disposable database")
def test_platform_queue_atomic_publication_and_notice_replay():
    from sqlalchemy import create_engine

    from backend.platform_queue import dispatch_notice, record_notice, run_once
    from backend.platform_queue import schema as queue_schema

    schema = "w6_test_" + uuid4().hex
    url = os.environ["W6_TEST_POSTGRES_URL"]
    admin = create_engine(url)
    engine = create_engine(url, connect_args={"options": "-c search_path=" + schema})
    with admin.begin() as tx:
        tx.exec_driver_sql(f"CREATE SCHEMA {schema}")
    try:
        queue_ddl = Path(queue_schema.__file__).with_name("migration.sql").read_text(encoding="utf-8")
        with engine.begin() as tx:
            tx.exec_driver_sql(queue_ddl)
            for statement in DDL:
                tx.exec_driver_sql(statement)
        assessor = SyntheticAssessor()
        service = create_service(engine, assessor)
        catalog = {CATALOG_TOPIC: catalog_handler(service), FINANCE_TOPIC: finance_handler(service)}
        worker = {ASSESSMENT_KIND: assessment_handler(service)}
        test_plan = sample_plan("synthetic-a", "synthetic-b")
        test_plan["profileId"] = "synthetic-profile"
        draft = service.create("synthetic-owner", {"title": "Synthetic PG test", "plan": test_plan})
        service.create("different-owner", {"title": "Other", "plan": test_plan})
        assert run_once(engine, worker)
        assert run_once(engine, worker)
        assert not run_once(engine, worker)
        assert service.get("synthetic-owner", draft["id"])["assessment"]["validation"]["status"] == "feasible"
        reassigned = assessor.events["synthetic-a"]
        reassigned.update(version=2, venueId="synthetic-remote")
        with engine.begin() as tx:
            record_notice(tx, topic=CATALOG_TOPIC, dedupe_id="synthetic-move",
                          payload={"eventId": "synthetic-a", "venueId": "synthetic-gym"})
            assert dispatch_notice(tx, catalog).dedupe_id == "synthetic-move"
            assert dispatch_notice(tx, catalog) is None
        assert run_once(engine, worker)
        assert run_once(engine, worker)
        assert not run_once(engine, worker)
        current = service.get("synthetic-owner", draft["id"])
        assert current["assessment"]["validation"]["status"] == "infeasible"
        assert current["approved"]["validation"]["status"] == "feasible"

        with engine.begin() as tx:
            notice = record_notice(tx, topic=FINANCE_TOPIC, dedupe_id="synthetic-reprice", payload={
                "ownerId": "synthetic-owner", "resourceKind": "assignment",
                "resourceId": '["synthetic-a",null]', "version": 2,
            })
            assert dispatch_notice(tx, catalog).dedupe_id == notice.dedupe_id
        assert run_once(engine, worker)
        assert not run_once(engine, worker)
    finally:
        engine.dispose()
        with admin.begin() as tx:
            tx.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()
