import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.platform.app import create_app
from backend.platform.config import Settings
from backend.platform import synthetic
from contracts.v1.fixtures import build_fixture


def test_default_runtime_has_typed_missing_road():
    fixture = next(case["data"] for case in build_fixture()["cases"] if case["name"] == "road-west")
    with TestClient(create_app(Settings(), register_domains=True)) as client:
        response = client.post("/routes/estimate", json={"networkVersion": "unknown-graph",
                                                         "pairs": [fixture["pair"]]})
        assert response.status_code == 200
        result = response.json()["estimates"][0]
        assert (result["status"], result["durationSeconds"], result["distanceMeters"]) == ("unavailable", None, None)


def test_private_finance_edit_publishes_a_transactional_notice():
    dsn = os.environ.get("SCOREKEEPER_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set SCOREKEEPER_TEST_DATABASE_URL to a migrated scratch PostgreSQL instance")

    from sqlalchemy import create_engine, text

    owner = f"test-owner-{uuid4()}"
    token = "private-test-token-for-integration"
    settings = Settings(mode="private", token=token, owner_id=owner, database_url=dsn)
    with TestClient(create_app(settings, register_domains=True)) as client:
        url = "/finance/profiles/test-profile"
        assert client.get(url).status_code == 401
        assert client.get("/readyz").status_code == 200
        client.headers["Authorization"] = f"Bearer {token}"
        edit = {"expectedVersion": 0, "terms": {"work": {"hourlyUsd": "60.00"}}}
        response = client.put(url, json=edit)
        assert response.status_code == 200, response.text
        assert client.get(url).json()["version"] == 1
        assert client.put(url, json=edit).status_code == 409

    engine = create_engine(dsn, hide_parameters=True)
    try:
        with engine.begin() as connection:
            notices = connection.execute(text("""
                DELETE FROM platform_outbox
                WHERE topic = 'finance.changed' AND payload ->> 'ownerId' = :owner
                RETURNING payload
            """), {"owner": owner}).scalars().all()
            connection.execute(text("DELETE FROM finance_revisions WHERE owner_id = :owner"), {"owner": owner})
        assert notices == [{"ownerId": owner, "resourceKind": "profile", "resourceId": "test-profile", "version": 1}]
    finally:
        engine.dispose()


def test_spatial_catalog_index_function_resolves_on_restore_search_path():
    dsn = os.environ.get("SCOREKEEPER_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set SCOREKEEPER_TEST_DATABASE_URL to a migrated scratch PostgreSQL instance")

    from sqlalchemy import create_engine, text

    engine = create_engine(dsn, hide_parameters=True)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("SET LOCAL search_path = ''")
            point = connection.execute(text("""
                SELECT public.ST_AsText(public.ts_catalog_venue_point(:body))
            """), {"body": '{"point":{"latitude":37,"longitude":-121}}'}).scalar_one()
        assert point == "POINT(-121 37)"
    finally:
        engine.dispose()


def test_fixture_catalog_draft_assessment_and_reviewed_formats():
    dsn = os.environ.get("SCOREKEEPER_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set SCOREKEEPER_TEST_DATABASE_URL to a migrated scratch PostgreSQL instance")

    from backend.platform.domain_routes import runtime_services
    from backend.platform_queue import run_once

    settings = Settings(owner_id=f"synthetic-run-{uuid4()}", database_url=dsn)
    app = create_app(settings, register_domains=True)
    with TestClient(app) as client:
        assert client.get("/readyz").json()["database"] == "reachable"
        catalog = client.get("/events", params={"bbox": "-81,34,-76,38", "sportId": "basketball"})
        assert catalog.status_code == 200, catalog.text
        west = next(row["event"] for row in catalog.json()["events"] if row["event"]["name"] == "Synthetic West Game")
        north = next(row["event"] for row in catalog.json()["events"] if row["event"]["name"] == "Synthetic North Game")
        ref = {"eventId": west["id"]}
        football = client.get("/events", params={"bbox": "-81,34,-76,38", "sportId": "football"})
        football.raise_for_status()
        early = {"eventId": football.json()["events"][0]["event"]["id"]}
        profile = client.put("/finance/profiles/default", json={
            "expectedVersion": 0, "terms": {"work": {"hourlyUsd": "60"}, "travelHourlyUsd": "25"},
        })
        assert profile.status_code == 200, profile.text
        bookmark = client.post("/pins", json={"venueId": west["venueId"], "eventId": west["id"]})
        assert bookmark.status_code == 200, bookmark.text
        assert client.get("/pins").json()[0]["id"] == bookmark.json()["id"]
        plan = {
            "origin": {"id": None, "point": synthetic.RALEIGH, "coordinateVersion": None},
            "availability": synthetic.AVAILABILITY,
            "planningTimeZone": "America/New_York",
            "orderedRefs": [ref],
            "selections": {"required": [ref], "preferred": [], "excluded": [], "finalRef": ref},
        }
        preview_input = {key: plan[key] for key in ("origin", "availability", "planningTimeZone")}
        preview_input.update(originTimeZone=plan["planningTimeZone"], orderedRefs=[ref, early])
        auto = client.post("/route-builder/preview", json={"input": preview_input, "optimize": True})
        manual = client.post("/route-builder/preview", json={"input": preview_input, "optimize": False})
        assert auto.status_code == manual.status_code == 200, (auto.text, manual.text)
        auto, manual = auto.json(), manual.json()
        assert auto["status"] == "feasible", auto
        assert auto["optimal"] and [item["eventId"] for item in auto["orderedRefs"]] == [early["eventId"], ref["eventId"]]
        assert auto["driveSeconds"] == sum(stop["driveSeconds"] for stop in auto["stops"])
        assert all(stop["arrivalUtc"] for stop in auto["stops"])
        assert manual["status"] == "infeasible" and not manual["optimal"]
        assert [item["eventId"] for item in manual["orderedRefs"]] == [ref["eventId"], early["eventId"]]
        assert any(problem["lateSeconds"] > 0 and problem["ref"]["eventId"] == early["eventId"]
                   for problem in manual["conflicts"] if problem["lateSeconds"] is not None)
        preview_input["orderedRefs"] = [ref, early, {"eventId": north["id"]}]
        overlap = client.post("/route-builder/preview", json={"input": preview_input, "optimize": True}).json()
        assert overlap["status"] == "infeasible" and len(overlap["orderedRefs"]) == 3
        assert {"code": "OVERLAP", "ref": north["id"], "from": west["id"]} in [
            {"code": problem["code"], "ref": problem["ref"]["eventId"], "from": problem["fromRef"]["eventId"]}
            for problem in overlap["conflicts"] if problem["ref"] and problem["fromRef"]
        ]
        preview_input["orderedRefs"] = [ref, {"eventId": "unknown-game"}]
        unresolved = client.post("/route-builder/preview", json={"input": preview_input, "optimize": True}).json()
        assert unresolved["status"] == "indeterminate" and len(unresolved["orderedRefs"]) == 2
        assert unresolved["conflicts"][0]["code"] == "EVENT_MISSING"

        created = client.post("/itineraries", json={"title": "Fixture trip", "plan": plan})
        assert created.status_code in (200, 201), created.text
        draft = created.json()
        jobs = runtime_services(settings, app.state.engine).jobs
        for _ in range(25):
            if not run_once(app.state.engine, jobs):
                break
            draft = client.get(f"/itineraries/{draft['id']}").json()
            if draft["assessment"]["status"] == "complete":
                break
        assert draft["assessment"]["validation"]["status"] == "feasible", draft["assessment"]
        assert draft["assessment"]["validation"]["legEstimates"][0]["distanceMeters"] > 0
        assert draft["assessment"]["ledger"]["grossCents"] > 0
        assert draft["assessment"]["ledger"]["netCents"] is not None
        for format_name, marker in (("csv", "Synthetic West Game"), ("html", "Synthetic West Game"),
                                    ("ics", "BEGIN:VEVENT")):
            output = client.get(f"/itineraries/{draft['id']}/export", params={
                "format": format_name, "revision": 1, "reviewToken": draft["reviewToken"],
            })
            assert output.status_code == 200, output.text
            assert marker in output.text

        open_plan = {
            **plan, "originTimeZone": plan["planningTimeZone"], "filters": {"sportIds": ["basketball"]},
            "searchScope": {"bbox": list(synthetic.REGIONAL_BBOX)}, "profileId": "default", "action": "generate",
            "orderedRefs": [], "fixedCommitments": [],
            "selections": {"required": [], "preferred": [], "excluded": [], "finalRef": None},
        }
        request = {"input": open_plan, "objective": "compare", "requestedCount": 3,
                   "idempotencyKey": "join-fixture"}
        submitted = client.post("/optimization/jobs", json=request)
        assert submitted.status_code in (200, 202), submitted.text
        job_id = submitted.json()["id"]
        assert client.post("/optimization/jobs", json=request).json()["id"] == job_id
        job_url = f"/optimization/jobs/{job_id}"
        for _ in range(25):
            if not run_once(app.state.engine, jobs):
                break
            job = client.get(job_url).json()
            if job["status"] in {"completed", "failed"}:
                break
        job = client.get(job_url).json()
        assert job["status"] == "completed", job
        routes = job["results"]
        assert len({route["terminalRegion"] for route in routes}) == 3
        assert all(route["validation"]["status"] == "feasible" for route in routes)
        selection = {"jobId": job_id, "resultId": routes[0]["id"], "targetDraftId": None}
        preview = client.post("/itineraries/adopt/preview", json=selection)
        assert preview.status_code == 200, preview.text
        adopted = client.post("/itineraries/adopt", json={
            **selection, "expectedDraftVersion": None, "previewFingerprint": preview.json()["previewFingerprint"],
            "idempotencyKey": "adopt-join-fixture",
        })
        assert adopted.status_code in (200, 201), adopted.text
        assert adopted.json()["plan"]["orderedRefs"] == routes[0]["orderedRefs"]
