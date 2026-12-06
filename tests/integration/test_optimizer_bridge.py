from contextlib import contextmanager
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.optimization import create_router
from backend.catalog.reader import CatalogReader
from backend.finance import models as money
from backend.finance.repository import FrozenFinance
from backend.ingestion.schedules.partition import instant
from backend.ingestion.schedules.publication import CanonicalPublisher
from backend.ingestion.schedules.storage import SQLiteStore
from backend.optimization.jobs import Record
from backend.optimization.models import Comparison
from backend.optimization.snapshot import InputsExpired
from backend.platform import synthetic
from backend.platform.optimizer_bridge import build_optimizer, build_optimizer_handler
from backend.platform_queue.runner import JobFailure


class QueueFixture:
    def __init__(self):
        self.keys, self.records = {}, {}

    def find(self, principal_id, key):
        return self.get(principal_id, self.keys.get((principal_id, key)))

    def enqueue(self, principal_id, key, submission):
        job_id = f"job-{len(self.records) + 1}"
        self.keys[principal_id, key] = job_id
        record = Record(id=job_id, status="queued", submission=submission)
        self.records[principal_id, job_id] = record
        return record

    def get(self, principal_id, job_id):
        return self.records.get((principal_id, job_id))

    def lease(self, job_id):
        submission = self.get("owner", job_id).submission.model_dump(mode="json", by_alias=True)
        return SimpleNamespace(job=SimpleNamespace(payload=submission))

    def complete(self, job_id, value):
        record = self.get("owner", job_id)
        self.records["owner", job_id] = record.model_copy(update={
            "status": "completed", "comparison": Comparison.model_validate(value),
        })


@pytest.fixture
def joined(tmp_path):
    path = tmp_path / "catalog.sqlite3"

    class FileStore:
        @contextmanager
        def transaction(self, *, write=False):
            connection = SQLiteStore(path)
            try:
                with connection.transaction(write=write) as state:
                    yield state
            finally:
                connection.close()

    store = FileStore()
    synthetic.seed(CanonicalPublisher(store))
    reader = CatalogReader(store)
    refs = {event["name"]: money.AssignmentRef(event["id"]) for event in reader.health_facts()["events"]}
    profile = money.ProfileSnapshot("fixture-compensation", 1, work=money.WorkTerms(hourly_usd=Decimal("60")))
    amounts = {"West": 10000, "North": 14000, "South": 12000}
    states = {refs[f"Synthetic {name} Game"]: money.AssignmentState(
        refs[f"Synthetic {name} Game"], money.AssignmentStatus.CONFIRMED if name == "West" else money.AssignmentStatus.AVAILABLE,
        money.WorkTerms(fixed_fee_cents=amount),
    ) for name, amount in amounts.items()}
    context = SimpleNamespace(profile=profile, expenses=(), states=states, calls=[])

    def freeze_finance(owner, request, candidates):
        assert owner == "owner"
        assert request.plan.profile_id == context.profile.profile_id
        context.calls.append(candidates)
        assignment_states = tuple(context.states[ref] for ref in candidates if ref in context.states)
        return FrozenFinance(context.profile, assignment_states, context.expenses,
                             tuple((ref, 1) for ref in candidates), ())

    queue = QueueFixture()
    jobs, handler = build_optimizer(queue, reader, synthetic.make_estimator(), network_version=synthetic.NETWORK_VERSION,
                                    clock=lambda: instant(synthetic.CLOCK), freeze_finance=freeze_finance,
                                    include_geometry=True)
    app = FastAPI()
    app.include_router(create_router(jobs, lambda: "owner"))
    context.__dict__.update(client=TestClient(app), queue=queue, handler=handler, refs=refs)
    try:
        yield context
    finally:
        context.client.close()


def request_body(*, key="compare", required=(), fixed=()):
    return {
        "idempotencyKey": key,
        "input": {
            "origin": {"id": None, "point": synthetic.RALEIGH, "coordinateVersion": None},
            "originTimeZone": synthetic.EASTERN_TIME, "planningTimeZone": synthetic.EASTERN_TIME,
            "availability": synthetic.AVAILABILITY, "filters": {"sportIds": ["basketball"]},
            "searchScope": {"bbox": list(synthetic.REGIONAL_BBOX)}, "profileId": "fixture-compensation",
            "orderedRefs": [], "fixedCommitments": list(fixed), "action": "generate",
            "selections": {"required": [{"eventId": ref.event_id} for ref in required],
                           "excluded": [], "preferred": [], "finalRef": None},
        },
    }


def submit(context, body):
    response = context.client.post("/optimization/jobs", json=body)
    assert response.status_code == 202, response.text
    return response.json()


def finish(context, queued):
    job_id = queued["id"]
    result = context.handler(context.queue.lease(job_id))
    context.queue.complete(job_id, result)
    response = context.client.get(f"/optimization/jobs/{job_id}")
    assert response.status_code == 200, response.text
    return response.json()


def test_compare_uses_frozen_catalog_roads_and_finance_on_worker_replay(joined):
    body = request_body()
    queued = submit(joined, body)
    assert queued["snapshot"]["asOf"] == synthetic.CLOCK
    assert queued["snapshot"]["networkVersion"] == synthetic.NETWORK_VERSION
    assert queued["snapshot"]["profileVersion"] == "fixture-compensation:1"
    assert len(queued["snapshot"]["eventRevisions"]) == 3
    assert len(joined.calls) == 1 and len(joined.calls[0]) == 3
    assert submit(joined, body) == queued
    joined.profile = replace(joined.profile, version=2, travel_hourly_usd=Decimal("20"))
    joined.states.clear()
    completed = finish(joined, queued)
    assert len(joined.calls) == 1
    assert completed["outcome"] == "complete"
    assert completed["snapshot"]["dependencyFingerprint"] == queued["snapshot"]["dependencyFingerprint"]
    assert len(completed["presetResults"]["balanced"]) == 3
    assert len({route["terminalRegion"] for route in completed["results"]}) == 3
    refs = joined.refs
    by_ref = {route["orderedRefs"][0]["eventId"]: route for route in completed["results"]}
    for region, cents in (("west", 10000), ("north", 14000), ("south", 12000)):
        route = by_ref[refs[f"Synthetic {region.title()} Game"].event_id]
        seconds, meters = synthetic.CORRIDORS[region][1:]
        details = completed["routeDetails"][route["id"]]
        assert (details["driveSeconds"], details["distanceMeters"], details["corridorKnown"]) == (seconds, meters, True)
        assert route["ledger"]["netCents"] == cents
        assert route["ledger"]["committedSeconds"] == seconds + 12600
        assert route["ledger"]["travelPayCents"] == 0
        assert details["confirmedAssignments"] == int(region == "west")
        assert details["projectedAssignments"] == int(region != "west")
    expected = joined.queue.get("owner", queued["id"]).comparison
    assert joined.handler(joined.queue.lease(queued["id"])) == expected.model_dump(mode="json", by_alias=True)
    assert all(route.ledger.unpaid_driving_seconds == route.validation.travel_seconds for route in expected.results)
    assert all("financeTimeline" not in route["validation"]
               for route in expected.model_dump(mode="json", by_alias=True)["results"])


def test_missing_fare_excludes_route_from_ranking_until_real_expense_is_frozen(joined):
    ref = joined.refs["Synthetic North Game"]
    fixed = {
        "id": "north-rail", "mode": "rail", "fromPoint": synthetic.RALEIGH,
        "toPoint": synthetic.CORRIDORS["north"][0], "fromZone": synthetic.EASTERN_TIME, "toZone": synthetic.EASTERN_TIME,
        "departureUtc": "2026-12-05T20:00:00Z", "arrivalUtc": "2026-12-05T21:00:00Z",
        "boardingMarginSeconds": 900, "arrivalMarginSeconds": 900, "expenseId": "rail-fare", "billable": False,
        "locked": True,
    }
    queued = submit(joined, request_body(required=(ref,), fixed=(fixed,)))
    missing = finish(joined, queued)
    assert len(missing["results"]) == 1
    assert missing["presetResults"]["balanced"] == []
    ledger = missing["results"][0]["ledger"]
    assert ledger["netCents"] is None and ledger["workPayCents"] == 14000
    assert ledger["missingLines"] == [{"expenseLineId": "expense:rail-fare", "kind": "fare", "reason": "fare_unknown",
                                       "ref": None}]
    joined.expenses = (
        money.Expense("rail-fare", money.ExpenseKind.FARE, money.CostBasis.FORECAST, 2800, leg_id="fixed:north-rail"),
        money.Expense("rail-fare", money.ExpenseKind.FARE, money.CostBasis.ACTUAL, 3200, leg_id="fixed:north-rail"),
    )
    stale = request_body(key="priced", required=(ref,), fixed=(fixed,))
    stale["expectedExpenseVersion"] = missing["search"]["versions"]["expenseVersion"]
    rejected = joined.client.post("/optimization/jobs", json=stale)
    assert rejected.status_code == 409 and rejected.json()["code"] == "OPTIMIZATION_EXPENSE_VERSION_CHANGED"
    retried = finish(joined, submit(joined, request_body(key="priced", required=(ref,), fixed=(fixed,))))
    ledger = retried["results"][0]["ledger"]
    assert ledger["netCents"] == 10800 and ledger["knownExpenseCents"] == 3200
    assert [line["valuation"] for line in ledger["lines"] if line["kind"] == "fare"] == ["actual"]
    assert retried["search"]["versions"]["expenseVersion"] != missing["search"]["versions"]["expenseVersion"]
    assert joined.client.get(f"/optimization/jobs/{queued['id']}").json() == missing


def test_unavailable_assignment_and_off_scope_requirement_retain_distinct_reasons(joined):
    west = joined.refs["Synthetic West Game"]
    joined.states[west] = replace(joined.states[west], status=money.AssignmentStatus.UNAVAILABLE)
    blocked = finish(joined, submit(joined, request_body(required=(west,))))
    assert blocked["outcome"] == "no_feasible_route"
    assert {reason["code"] for reason in blocked["reasons"]} >= {"ASSIGNMENT_UNAVAILABLE", "TIME_UNCONFIRMED"}
    london = joined.refs["Synthetic London Game"]
    outside = finish(joined, submit(joined, request_body(key="outside", required=(london,))))
    assert outside["outcome"] == "no_feasible_route"
    assert {reason["code"] for reason in outside["reasons"]} >= {"ROAD_OUT_OF_COVERAGE"}
    assert london.event_id in outside["snapshot"]["eventRevisions"]


def test_expired_authorization_is_a_permanent_worker_failure(joined):
    queued = submit(joined, request_body())
    handler = build_optimizer_handler(supports_inputs=lambda _: False)
    with pytest.raises(JobFailure) as failure:
        handler(joined.queue.lease(queued["id"]))
    assert (failure.value.error_code, failure.value.retryable) == (InputsExpired.code, False)


@pytest.mark.parametrize("updates", [
    {"searchScope": {"bbox": [-80, 38, -76, 34]}},
    {"filters": {"sportIds": "basketball"}},
    {"policy": {"breakAfterSeconds": 14400}},
])
def test_invalid_scope_and_policy_fail_before_finance_or_queue(joined, updates):
    body = request_body()
    body["input"].update(updates)
    response = joined.client.post("/optimization/jobs", json=body)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "INVALID_OPTIMIZATION_PLAN"
    assert not joined.calls and not joined.queue.records
