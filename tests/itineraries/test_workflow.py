import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.itineraries import create_router
from backend.itineraries.model import Problem
from backend.itineraries.repository import Repository
from backend.itineraries.service import Itineraries
from backend.itineraries.wire import v1_input
from synthetic import fixture, ref, sample_plan


def test_optimistic_retry_atomicity_and_reopen(tmp_path):
    path = tmp_path / "route.db"
    service, assessor, jobs = fixture(path)
    payload = {"title": "Synthetic conflict rehearsal", "plan": sample_plan("synthetic-a")}
    saved = service.create("owner", payload, "create")
    assert service.create("owner", payload, "create") == saved
    with pytest.raises(Problem) as duplicate:
        service.create("owner", {"title": "different"}, "create")
    assert duplicate.value.body["code"] == "IDEMPOTENCY_CONFLICT"

    def edit(name):
        try:
            return service.patch("owner", saved["id"], 1, {"title": name}, name)["version"]
        except Problem as failure:
            return failure.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, ["First edit", "Second edit"])) == [2, 409]
    assert len(jobs()) == 2
    assert service.get("owner", saved["id"], 1)["title"] == payload["title"]
    assert len(service.revisions("owner", saved["id"])) == 2
    reopened = Itineraries(Repository.sqlite(str(path)), assessor)
    rows = reopened.library("owner", 1, None)["items"]
    assert reopened.get("owner", rows[0]["id"])["version"] == 2
    assert not reopened.library("other", 10, None)["items"]
    with pytest.raises(Problem) as access:
        reopened.get("other", saved["id"])
    assert access.value.status == 404


def test_library_scoped_cursor_and_no_partial_failed_edit(tmp_path):
    service, _, jobs = fixture(tmp_path / "route.db")
    service.clock = lambda: "2026-12-01T00:00:00Z"
    for name in ("Home", "Away", "Remote"):
        service.create("owner", {"title": name})
    first = service.library("owner", 2, None)
    remaining = service.library("owner", 2, first["nextCursor"])
    assert len(first["items"]) == 2
    assert len(remaining["items"]) == 1
    assert {item["title"] for item in first["items"] + remaining["items"]} == {"Home", "Away", "Remote"}
    with pytest.raises(Problem) as cursor:
        service.library("owner", 2, "%%%")
    assert cursor.value.status == 422
    day = first["items"][0]
    bad = sample_plan("synthetic-a")
    bad["policy"] = {"maxDailyDriveHours": 12.5}
    with pytest.raises(Problem) as edit:
        service.patch("owner", day["id"], 1, {"plan": bad}, "policy-edit")
    assert edit.value.status == 422
    assert service.get("owner", day["id"])["version"] == 1
    assert len(jobs()) == 3


def test_round_trip_pinned_v1_plan_and_fixed_commitment(tmp_path):
    service, _, _ = fixture(tmp_path / "route.db")
    examples = json.loads(Path("contracts/v1/fixtures.json").read_text(encoding="utf-8"))
    data = next(case["data"] for case in examples["cases"] if case["name"] == "open-plan")
    data["fixedCommitments"] = [{
        "id": "synthetic-fixed-rail", "mode": "rail",
        "fromPoint": {"latitude": 35.7, "longitude": -78.5},
        "toPoint": {"latitude": 36.2, "longitude": -78.8},
        "fromZone": "America/New_York", "toZone": "America/New_York",
        "departureUtc": "2026-11-01T12:00:00Z", "arrivalUtc": "2026-11-01T13:00:00Z",
        "boardingMarginSeconds": 1200, "arrivalMarginSeconds": 600,
        "expenseId": "synthetic-fare", "billable": False, "locked": True,
    }]
    draft = service.create("owner", {"plan": data})
    saved = service.get("owner", draft["id"])["plan"]
    assert v1_input(saved) == v1_input(data)


def test_finance_notice_keeps_owner_and_session_scope(tmp_path):
    service, _, jobs = fixture(tmp_path / "route.db")
    first = sample_plan("synthetic-a")
    first["orderedRefs"][0]["sessionId"] = "synthetic-session-a"
    first["selections"]["required"][0]["sessionId"] = "synthetic-session-a"
    one = service.create("owner", {"plan": first})
    service.create("other", {"plan": first})
    service.create("owner", {"plan": sample_plan("synthetic-a")})
    notice = {
        "ownerId": "owner", "resourceKind": "assignment", "resourceId": '["synthetic-a","synthetic-session-a"]',
        "dedupeId": "synthetic-assignment-change", "version": 2,
    }
    with service.repository.transaction() as tx:
        [queued] = service.finance_change(notice, transaction=tx)
        assert queued["draftId"] == one["id"]
        assert service.finance_change(notice, transaction=tx) == []
    assert len(jobs()) == 4


def test_relocation_cancellation_replay_and_previous_snapshot(tmp_path):
    service, assessor, jobs = fixture(tmp_path / "route.db")
    draft = service.create("owner", {"plan": sample_plan("synthetic-a", "synthetic-b", final="synthetic-b")})
    assert service.assess_job(jobs()[0])["status"] == "complete"
    first = service.get("owner", draft["id"])
    assert first["approved"]["validation"]["status"] == "feasible"
    requested = service.request_validation("owner", draft["id"], 1)
    delayed = service.prepare_assessment(requested)
    reassigned = assessor.events["synthetic-a"]
    reassigned.update(version=2, venueId="synthetic-remote")
    stale = service.get("owner", draft["id"])
    assert stale["assessment"]["freshness"] == "stale"
    move = {"dedupeId": "synthetic-relocation", "eventId": "synthetic-a", "venueId": "synthetic-gym"}
    [new] = service.catalog_change(move)
    assert service.catalog_change(move) == []
    assert service.get("owner", draft["id"])["assessment"]["previous"]["validation"]["status"] == "feasible"
    with service.repository.transaction(owner="owner") as tx:
        assert service.publish_assessment(tx, requested, delayed)["status"] == "superseded"
    service.assess_job(new)
    assessment = service.get("owner", draft["id"])
    assert assessment["approved"] == first["approved"]
    assert assessment["assessment"]["validation"]["violations"][0]["code"] == "insufficient_gap"

    reassigned.update(version=3, status="cancelled")
    [cancelled] = service.catalog_change({"dedupeId": "synthetic-cancel", "eventId": "synthetic-a"})
    service.assess_job(cancelled)
    assessment = service.get("owner", draft["id"])
    assert assessment["assessment"]["validation"]["violations"][0]["code"] == "required_cancelled"
    assert assessment["plan"]["selections"]["required"] == [ref("synthetic-a"), ref("synthetic-b")]
    assert assessment["plan"]["selections"]["finalRef"] == ref("synthetic-b")
    approved = service.approve("owner", draft["id"], 1, assessment["reviewToken"])
    assert approved["version"] == 2
    assert approved["approved"]["validation"]["status"] == "infeasible"
    assert service.get("owner", draft["id"], 1)["approved"] == first["approved"]


def test_changed_dependencies_requeue_without_notice(tmp_path):
    service, assessor, jobs = fixture(tmp_path / "route.db")
    saved = service.create("owner", {"plan": sample_plan("synthetic-a")})
    old = jobs()[0]
    prepared = service.prepare_assessment(old)
    assessor.events["synthetic-a"].update(version=2)
    with service.repository.transaction(owner="owner") as tx:
        assert service.publish_assessment(tx, old, prepared)["status"] == "inputs_changed"
    assert service.assess_job(old)["status"] == "superseded"
    assert service.assess_job(jobs()[-1])["status"] == "complete"
    reopened = service.get("owner", saved["id"])
    assert reopened["approved"]["pins"]["eventRevisions"] == {"synthetic-a": 1}
    assert reopened["assessment"]["pins"]["eventRevisions"] == {"synthetic-a": 2}


def test_adoption_retries_refresh_preview_and_keeps_open_sibling(tmp_path):
    service, assessor, jobs = fixture(tmp_path / "route.db")
    owner = "synthetic-owner"
    selection = {"jobId": "synthetic-job", "resultId": "synthetic-result", "targetDraftId": None}
    original = service.adopt_preview(owner, selection)
    assessor.events["synthetic-a"].update(version=2, venueId="synthetic-remote")
    request = dict(selection, expectedDraftVersion=None, previewFingerprint=original["previewFingerprint"],
                   idempotencyKey="adopt")
    with pytest.raises(Problem) as conflict:
        service.adopt(owner, request)
    preview = conflict.value.body["details"]["preview"]
    assert {change["field"] for change in preview["changes"]} == {"eventRevisions"}
    request["previewFingerprint"] = preview["previewFingerprint"]
    left = service.adopt(owner, request)
    assert left == service.adopt(owner, request)
    right = service.adopt(owner, dict(request, idempotencyKey="sibling"))
    assert left["id"] != right["id"]
    service.assess_job(jobs()[0])
    service.patch(owner, left["id"], 1, {"plan": sample_plan("synthetic-a", "synthetic-b", final="synthetic-b")})
    assert service.get(owner, right["id"])["plan"]["selections"]["finalRef"] is None
    assert service.adopt_preview(owner, selection)["orderedRefs"] == [ref("synthetic-a"), ref("synthetic-b")]
    with pytest.raises(Problem):
        service.adopt_preview("other", selection)
    target = dict(selection, targetDraftId=right["id"])
    update_preview = service.adopt_preview(owner, target)
    service.expense(owner, right["id"], 1, {
        "lineId": "parking-a", "kind": "parking", "assignmentRef": ref("synthetic-a"),
        "amountCents": 1234, "status": "forecast",
    })
    with pytest.raises(Problem) as changed:
        service.adopt(owner, dict(target, expectedDraftVersion=1, previewFingerprint=update_preview["previewFingerprint"],
                                  idempotencyKey="update"))
    fresh = changed.value.body["details"]["preview"]
    updated = service.adopt(owner, dict(target, expectedDraftVersion=2, previewFingerprint=fresh["previewFingerprint"],
                                        idempotencyKey="update"))
    assert updated["id"] == right["id"] and updated["version"] == 3
    assert updated["expenses"][0]["amountCents"] == 1234
    service.assess_job(jobs()[-1])
    assert service.get(owner, right["id"])["assessment"]["ledger"]["netCents"] == 13243

    submitted = []
    service.optimize = lambda tx, principal, data: submitted.append((principal, data)) or {"id": "synthetic-new-job"}
    assert service.improve(owner, left["id"], 2, "find_more", "find") == {"id": "synthetic-new-job"}
    assert service.improve(owner, left["id"], 2, "find_more", "find") == {"id": "synthetic-new-job"}
    assert submitted[0][1]["plan"]["lockedRefs"] == [ref("synthetic-a"), ref("synthetic-b")]
    assert submitted[0][1]["plan"]["selections"]["finalRef"] == ref("synthetic-b")
    service.improve(owner, left["id"], 2, "explore", "explore")
    assert len(submitted) == 2
    assert submitted[1][1]["plan"] is None
    assert submitted[1][1]["adoptedFrom"]["jobId"] == "synthetic-job"
    assert service.get(owner, right["id"])["plan"]["selections"]["finalRef"] is None


def test_private_http_exports_and_reviewed_history_during_edit(tmp_path):
    service, assessor, jobs = fixture(tmp_path / "route.db")
    app = FastAPI()
    allowed_sessions = {"one": "owner", "two": "other"}

    @app.middleware("http")
    async def fixture_principal(request, call_next):
        request.state.principal_id = allowed_sessions.get(request.headers.get("x-synthetic-session"))
        return await call_next(request)

    app.include_router(create_router(service), prefix="/api")
    with TestClient(app, headers={"x-synthetic-session": "one"}) as client:
        new = client.post("/api/itineraries", json={"plan": sample_plan("synthetic-a", "synthetic-tbd")})
        assert new.status_code == 201
        path = "/api/itineraries/" + new.json()["id"]
        assert service.assess_job(jobs()[0])["status"] == "complete"
        review = client.get(path + "/revisions/1").json()
        assert review["untimedWorkCount"] == 1
        assert client.patch(path, json={"expectedDraftVersion": 1, "title": "Later edit"}).status_code == 200
        query = {"format": "csv", "revision": 1, "reviewToken": review["reviewToken"]}
        download = client.get(path + "/export", params=query)
        assert download.status_code == 200
        assert download.headers["Cache-Control"] == "private, no-store"
        assert download.headers["Content-Disposition"] == 'attachment; filename="itinerary-r1.csv"'
        assert download.headers["Content-Type"].startswith("text/csv")
        assert "=1+1 <Arena>" in download.text
        assert client.get(path + "/export", params=query, headers={"x-synthetic-session": "two"}).status_code == 404
        assessor.events["synthetic-a"].update(version=2)
        notice = {"dedupeId": "synthetic-updated", "eventId": "synthetic-a"}
        pending = service.catalog_change(notice)
        for job in pending:
            service.assess_job(job)
        blocked = client.get(path + "/export", params=query)
        assert blocked.status_code == 409
        assert blocked.json()["code"] == "EXPORT_REVIEW_CHANGED"
        assert "Content-Disposition" not in blocked.headers
        refreshed = client.get(path + "/revisions/1").json()
        allowed_sessions.pop("one")
        assert client.get(path + "/export", params={**query, "reviewToken": refreshed["reviewToken"]}).status_code == 401
