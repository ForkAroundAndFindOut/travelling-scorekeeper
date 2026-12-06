from dataclasses import dataclass
from types import SimpleNamespace
from typing import Annotated

import pytest
from fastapi import FastAPI, Header, Request
from fastapi.testclient import TestClient

from contracts.v1.planning import OptimizationJob
from backend.api.optimization import create_router
from backend.optimization.jobs import (
    OptimizationJobs, Record, ResultMissing, branch_request, create_job_handler,
)
from backend.optimization.models import Comparison, Document, DraftContext, Limits
from backend.optimization.snapshot import InputsExpired
from backend.optimization.wire import SubmitRequest, from_wire_request, to_plan_input

from tests.optimization.synthetic import (
    A, E1, E2, END, EXCLUDED, W1, W2, SyntheticFeasibility, SyntheticPricing, SyntheticRoads, vector,
)


class SyntheticCatalog:
    def __init__(self, inputs):
        self.inputs = inputs
        self.calls = []

    def capture(self, principal_id, request, explicit_refs):
        self.calls.append((principal_id, explicit_refs))
        return self.inputs


class SyntheticQueue:
    """In-process fixture for the W0 queue port and lease shape."""

    def __init__(self):
        self.keys = {}
        self.records = {}

    def find(self, principal_id, key):
        return self.get(principal_id, self.keys.get((principal_id, key)))

    def enqueue(self, principal_id, key, submission):
        existing = self.find(principal_id, key)
        if existing is not None:
            return existing
        job_id = f"synthetic-job-{len(self.records) + 1}"
        record = Record(id=job_id, status="queued", submission=submission)
        self.keys[principal_id, key] = job_id
        self.records[principal_id, job_id] = record
        return record

    def get(self, principal_id, job_id):
        return self.records.get((principal_id, job_id))

    def update(self, principal_id, job_id, **updates):
        self.records[principal_id, job_id] = self.get(principal_id, job_id).model_copy(update=updates)

    def lease(self, principal_id, job_id):
        self.update(principal_id, job_id, status="running")
        submission = self.get(principal_id, job_id).submission
        return SimpleNamespace(job=SimpleNamespace(payload=submission.model_dump(mode="json", by_alias=True)))

    def complete(self, principal_id, job_id, output):
        self.update(principal_id, job_id, status="completed", comparison=Comparison.model_validate(output))


def _principal(x_principal: Annotated[str, Header()]) -> str:
    return x_principal


@dataclass
class Harness:
    queue: SyntheticQueue
    catalog: SyntheticCatalog
    roads: SyntheticRoads
    jobs: OptimizationJobs
    client: TestClient


def harness(inputs, *, limits=Limits()):
    queue, catalog, roads = SyntheticQueue(), SyntheticCatalog(inputs), SyntheticRoads()
    jobs = OptimizationJobs(queue, catalog, roads, SyntheticFeasibility())
    api = FastAPI()
    api.state.optimization = jobs

    def service(request: Request) -> OptimizationJobs:
        return request.app.state.optimization

    api.include_router(create_router(service, _principal, limits=limits))
    return Harness(queue, catalog, roads, jobs, TestClient(api, headers={"x-principal": "owner-a"}))


def _payload(request, **changes):
    return SubmitRequest(input=to_plan_input(request.plan), idempotency_key="fixture-run-1",
                         **changes).model_dump(mode="json", by_alias=True)


def completed(harness, job_id, supports=lambda _: True):
    handler = create_job_handler(SyntheticFeasibility(), SyntheticPricing(), supports)
    lease = harness.queue.lease("owner-a", job_id)
    output = handler(lease)
    harness.queue.complete("owner-a", job_id, output)
    return output


def test_optimization_http_job_retry_and_adoption_boundary():
    request, inputs = vector(required=(A.ref, E2.ref), preferred=())
    harness_ = harness(inputs, limits=Limits(max_optional_candidates=1))
    body = _payload(request)
    response = harness_.client.post("/optimization/jobs", json=body)
    assert response.status_code == 202
    queued = response.json()
    job_id = queued["id"]
    assert queued["status"] == "queued"
    assert queued["outcome"] is None
    assert (A.ref, E2.ref, EXCLUDED.ref) == harness_.catalog.calls[0][1]
    assert "manifest" not in queued
    assert harness_.client.get(f"/optimization/jobs/{job_id}", headers={"x-principal": "owner-b"}).status_code == 404
    assert harness_.client.post("/optimization/jobs", json=body).json() == queued
    assert len(harness_.catalog.calls) == 1
    assert harness_.client.post("/optimization/jobs", json={**body, "objective": "balanced"}).status_code == 409

    lease = harness_.queue.lease("owner-a", job_id)
    assert harness_.client.get(f"/optimization/jobs/{job_id}").json()["status"] == "running"
    handler = create_job_handler(SyntheticFeasibility(), SyntheticPricing(), lambda _: True)
    first = handler(lease)
    harness_.catalog.inputs = inputs.model_copy(update={"candidates": (A,)})
    assert handler(harness_.queue.lease("owner-a", job_id)) == first
    harness_.queue.complete("owner-a", job_id, first)
    result = harness_.client.get(f"/optimization/jobs/{job_id}").json()
    assert result["status"] == "completed" and result["outcome"] == "partial"
    assert queued["snapshot"]["dependencyFingerprint"] == result["snapshot"]["dependencyFingerprint"]
    assert result["snapshot"]["roadEstimates"]
    shared = OptimizationJob.model_validate({
        key: value for key, value in result.items() if key not in {"search", "routeDetails", "failureCode"}
    })
    assert shared.results[0].ordered_refs[-1].event_id == E2.ref.event_id
    for route in shared.results:
        assert route.ordered_refs[-1].event_id == E2.ref.event_id
    candidate = harness_.jobs.adoption_candidate("owner-a", job_id, shared.results[0].id)
    assert candidate.manifest.inputs.versions == inputs.versions
    assert candidate.snapshot_id == queued["snapshot"]["dependencyFingerprint"]
    with pytest.raises(ResultMissing):
        harness_.jobs.adoption_candidate("owner-b", job_id, shared.results[0].id)


def test_expired_pins_and_failed_status_are_separate_from_no_route():
    request, inputs = vector()
    harness_ = harness(inputs)
    job_id = harness_.client.post("/optimization/jobs", json=_payload(request)).json()["id"]
    lease = harness_.queue.lease("owner-a", job_id)
    handler = create_job_handler(SyntheticFeasibility(), SyntheticPricing(), lambda _: False)
    with pytest.raises(InputsExpired):
        handler(lease)
    harness_.queue.update("owner-a", job_id, status="failed", failure_code=InputsExpired.code)
    failed = harness_.client.get(f"/optimization/jobs/{job_id}").json()
    assert failed["status"] == "failed" and failed["failureCode"] == InputsExpired.code
    assert failed["outcome"] is None


def test_branch_search_locks_existing_stops_and_preserves_original_scope():
    original, inputs = vector(candidates=(A, E1, E2, W1, W2, END))
    draft = original.plan.model_copy(update={
        "draft": DraftContext(draft_id="private-draft", version=4), "required_refs": (A.ref, END.ref),
        "final_ref": END.ref, "ordered_refs": (A.ref, E2.ref, END.ref),
    })
    improve = branch_request(original, draft, "improve", draft.ordered_refs)
    preserve = branch_request(original, draft, "find_more", draft.ordered_refs)
    explore = branch_request(original, draft, "explore", draft.ordered_refs)
    assert improve.plan.required_refs == (A.ref, END.ref) and improve.plan.locked_refs == ()
    assert preserve.plan.locked_refs == (A.ref, E2.ref, END.ref) and preserve.plan.draft.version == 4
    assert branch_request(original, draft, "find_more") == preserve
    assert explore.plan.final_ref is None and explore.plan.search_scope == original.plan.search_scope
    assert original.plan.final_ref is None and draft.final_ref == END.ref
    harness_ = harness(inputs)
    job_id = harness_.client.post("/optimization/jobs", json=_payload(preserve)).json()["id"]
    result = completed(harness_, job_id)
    assert result["draft"]["version"] == 4
    assert any([ref["eventId"] for ref in route["orderedRefs"]] == ["anchor", "east-first", "east-final", "shared-final"]
               for route in result["results"])
    for route in result["results"]:
        ids = [ref["eventId"] for ref in route["orderedRefs"]]
        assert [id_ for id_ in ids if id_ in {"anchor", "east-final", "shared-final"}] == [
            "anchor", "east-final", "shared-final",
        ]
    wire = SubmitRequest(input=to_plan_input(preserve.plan), idempotency_key="same")
    bad = wire.model_copy(update={"input": wire.input.model_copy(update={"locked_refs": [wire.input.ordered_refs[0]]})})
    with pytest.raises(ValueError, match="must lock every existing"):
        from_wire_request(bad, original.limits)


def test_add_estimate_requeues_exact_saved_expense_revision():
    request, inputs = vector()
    harness_ = harness(inputs.model_copy(update={"expenses": Document.from_value({})}))
    body = _payload(request)
    first = harness_.client.post("/optimization/jobs", json=body).json()["id"]
    completed(harness_, first)
    old = harness_.client.get(f"/optimization/jobs/{first}").json()
    first_missing = old["incompleteResultIds"][0]
    lines = next(route["ledger"]["missingLines"] for route in old["results"] if route["id"] == first_missing)
    assert lines == [{"expenseLineId": "east-parking", "kind": "parking", "reason": "estimate needed",
                      "ref": {"eventId": E2.ref.event_id, "sessionId": None}}]
    rerun = {**body, "idempotencyKey": "fixture-run-2", "expectedExpenseVersion": "synthetic-expenses-2"}
    assert harness_.client.post("/optimization/jobs", json=rerun).status_code == 409
    harness_.catalog.inputs = inputs.model_copy(update={
        "versions": inputs.versions.model_copy(update={"expense_version": "synthetic-expenses-2"}),
    })
    second = harness_.client.post("/optimization/jobs", json=rerun).json()["id"]
    completed(harness_, second)
    new = harness_.client.get(f"/optimization/jobs/{second}").json()
    assert not new["incompleteResultIds"]
    assert old == harness_.client.get(f"/optimization/jobs/{first}").json()
    assert old["snapshot"]["dependencyFingerprint"] != new["snapshot"]["dependencyFingerprint"]
