"""Synthetic private finance API fixtures using the production SQL on SQLite."""

import sqlite3
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient

from backend.api.finance import create_router
from backend.finance import price
from backend.finance.migrations.w7_finance_v1 import CREATE_FINANCE_REVISIONS
from backend.finance.models import AssignmentRef, AssignmentStatus, CostBasis, Expense, ExpenseKind, Segment, SegmentKind
from backend.finance.repository import FinanceNotFound, FinanceVersionConflict, FrozenFinance, SqlFinanceRepository
from backend.finance.wire import AssignmentTermsInput, ExpenseTermsInput, ProfileTermsInput


@pytest.fixture
def database(tmp_path):
    filename = tmp_path / "synthetic-finance.sqlite3"

    def connect():
        return sqlite3.connect(filename)

    connection = connect()
    try:
        connection.execute(CREATE_FINANCE_REVISIONS)
        connection.execute("CREATE TABLE synthetic_finance_outbox (owner_id TEXT, resource_kind TEXT, resource_id TEXT, version INTEGER)")
        connection.commit()
    finally:
        connection.close()
    return connect


def outbox(connection, change):
    connection.execute("INSERT INTO synthetic_finance_outbox VALUES (?, ?, ?, ?)",
                       (change.owner_id, change.resource_kind, change.resource_id, change.version))


@pytest.fixture
def repository(database):
    return SqlFinanceRepository(database, placeholder="?", on_change=outbox)


def test_freeze_coherent_revisions_with_private_baseline_override_and_history(repository):
    owner = "synthetic:owner"
    event = AssignmentRef("synthetic:tournament", "synthetic:round-one")
    sibling = AssignmentRef("synthetic:tournament", "synthetic:round-two")
    parking = Expense("synthetic:parking", ExpenseKind.PARKING, CostBasis.FORECAST, None, event, reason="parking_unknown")
    timeline = [Segment(SegmentKind.GAME, 3600, event)]
    repository.save_profile(owner, "synthetic:profile", 0, ProfileTermsInput(work={"hourlyUsd": "60.000000000001"}))
    first = repository.freeze(owner, "synthetic:profile", [event, sibling], [], baseline_expenses=[parking])

    repository.save_assignment(owner, event, 0, AssignmentTermsInput(status=AssignmentStatus.CONFIRMED))
    expense_fields = {"kind": "parking", "assignmentRef": {"eventId": event.event_id, "sessionId": event.session_id}}
    repository.save_expense(owner, parking.expense_id, 0, CostBasis.FORECAST,
                            ExpenseTermsInput(amountCents=2000, **expense_fields))
    second = repository.freeze(owner, "synthetic:profile", [sibling, event, event], [], baseline_expenses=[parking])
    assert second == repository.freeze(owner, "synthetic:profile", [event, sibling], [parking.expense_id],
                                       baseline_expenses=[parking])
    repository.save_expense(owner, parking.expense_id, 1, CostBasis.ACTUAL,
                            ExpenseTermsInput(amountCents=1800, **expense_fields))
    third = repository.freeze(owner, "synthetic:profile", [event, sibling], [], baseline_expenses=[parking])
    repository.save_profile(owner, "synthetic:profile", 1, ProfileTermsInput(work={"fixedFeeCents": 9000}))

    assert len({first.fingerprint, second.fingerprint, third.fingerprint}) == 3
    assert second.assignment_revisions == ((event, 1), (sibling, 0))
    assert first.expense_revisions == ((parking.expense_id, 0),)
    assert repository.get_profile(owner, "synthetic:profile", 1) == first.profile
    assert repository.get_profile(owner, "synthetic:profile").version == 2
    assert repository.get_expense(owner, parking.expense_id, 1).value[0].amount_cents == 2000
    assert {line.basis: line.amount_cents for line in third.expenses} == {CostBasis.FORECAST: 2000, CostBasis.ACTUAL: 1800}
    restored = FrozenFinance.from_payload(json.loads(json.dumps(third.to_payload())))
    assert restored == third and restored.fingerprint == third.fingerprint
    with pytest.raises(ValueError, match="Unsupported finance version"):
        FrozenFinance.from_payload({**third.to_payload(), "financeVersion": "synthetic:expired"})
    assert [price(timeline, f.profile, f.assignment_states, f.expenses).net_cents for f in (first, second, third)] == [None, 4000, 4200]
    with pytest.raises(FinanceNotFound):
        repository.freeze("synthetic:other", "synthetic:profile", [event], [parking.expense_id])


def test_failed_outbox_rolls_back_new_version(database, repository):
    repository.save_profile("synthetic:owner", "synthetic:profile", 0, ProfileTermsInput())

    def fail_after_write(connection, change):
        outbox(connection, change)
        raise RuntimeError("synthetic storage failure")

    failing = SqlFinanceRepository(database, placeholder="?", on_change=fail_after_write)
    with pytest.raises(RuntimeError):
        failing.save_profile("synthetic:owner", "synthetic:profile", 1, ProfileTermsInput())
    assert repository.get_profile("synthetic:owner", "synthetic:profile").version == 1
    connection = database()
    try:
        assert connection.execute("SELECT COUNT(*) FROM synthetic_finance_outbox").fetchone() == (1,)
    finally:
        connection.close()


def test_freeze_in_caller_transaction_sees_its_uncommitted_edit(database, repository):
    owner, profile = "synthetic:owner", "synthetic:profile"
    repository.save_profile(owner, profile, 0, ProfileTermsInput())
    connection = database()
    try:
        connection.execute("INSERT INTO finance_revisions (owner_id, resource_kind, resource_id, version, payload) "
                           "VALUES (?, 'profile', ?, 2, ?)", (owner, profile, '{"work":{"fixedFeeCents":1200}}'))
        frozen = repository.freeze_in_transaction(lambda sql, *args: connection.execute(sql, args).fetchall(),
                                                  owner, profile, [], [])
        assert frozen.profile.version == 2 and frozen.profile.work.fixed_fee_cents == 1200
    finally:
        connection.rollback()
        connection.close()
    assert repository.get_profile(owner, profile).version == 1


def test_concurrent_updates_have_one_winner_and_one_notice(database, repository):
    repository.save_profile("synthetic:owner", "synthetic:profile", 0, ProfileTermsInput())
    ready = Barrier(2, timeout=5)

    def save(hourly):
        ready.wait()
        try:
            snapshot = repository.save_profile("synthetic:owner", "synthetic:profile", 1,
                                               ProfileTermsInput(work={"hourlyUsd": hourly}))
            return "saved", snapshot.version
        except FinanceVersionConflict as stale:
            return "conflict", stale.current_version

    with ThreadPoolExecutor(max_workers=2) as threads:
        assert sorted(threads.map(save, ("45", "50"))) == [("conflict", 2), ("saved", 2)]
    connection = database()
    try:
        assert connection.execute("SELECT COUNT(*) FROM synthetic_finance_outbox WHERE version = 2").fetchone() == (1,)
    finally:
        connection.close()


def test_private_routes_stale_edit_and_strict_integer_cents(repository):
    def synthetic_principal(x_test_principal: str | None = Header(None)):
        return x_test_principal

    app = FastAPI()
    app.include_router(create_router(repository, synthetic_principal))
    client = TestClient(app)
    yours = {"X-Test-Principal": "synthetic:owner"}
    theirs = {"X-Test-Principal": "synthetic:other"}
    profile_url = "/finance/profiles/synthetic:profile"
    payload = {"expectedVersion": 0, "terms": {"work": {"hourlyUsd": "80.0001"}}}
    assert client.get(profile_url).status_code == 401
    initial = client.put(profile_url, headers=yours, json=payload)
    assert initial.status_code == 200 and initial.headers["cache-control"] == "no-store"
    assert initial.json()["work"]["hourlyUsd"] == "80.0001"
    not_found = client.get(profile_url, headers=theirs)
    assert not_found.status_code == 404 and not_found.headers["cache-control"] == "no-store"
    assert client.put(profile_url, headers=theirs, json=payload).json()["version"] == 1
    stale = client.put(profile_url, headers=yours, json=payload)
    assert stale.status_code == 409 and stale.json()["details"] == {"currentVersion": 1}
    assert client.get(profile_url + "?version=1", headers=yours).json() == initial.json()
    assert client.put(profile_url, headers=yours, json={**payload, "ownerId": "synthetic:other"}).status_code == 422

    assignment_url = "/finance/assignments?eventId=synthetic:cup&sessionId=synthetic:round-one"
    confirmed = client.put(assignment_url, headers=yours, json={"expectedVersion": 0, "terms": {"status": "confirmed"}})
    assert confirmed.status_code == 200 and confirmed.json()["value"]["status"] == "confirmed"
    assert client.get(assignment_url, headers=theirs).status_code == 404

    expense_url = "/finance/expenses/synthetic:parking"
    terms = {"kind": "parking", "amountCents": 1000, "assignmentRef": {"eventId": "synthetic:cup"}}
    edit = {"expectedVersion": 0, "basis": "forecast", "terms": terms}
    for bad_amount in (True, 1000.0, "1000", -1):
        invalid = client.put(expense_url, headers=yours, json={**edit, "terms": {**terms, "amountCents": bad_amount}})
        assert invalid.status_code == 422 and invalid.json()["code"] == "INVALID_FINANCE_INPUT"
    created = client.put(expense_url, headers=yours, json=edit)
    assert created.status_code == 200 and created.json()["value"][0]["amountCents"] == 1000
    renamed_scope = client.put(expense_url, headers=yours, json={**edit, "expectedVersion": 1,
        "terms": {**terms, "assignmentRef": {"eventId": "synthetic:unrelated"}}})
    assert renamed_scope.status_code == 422
    assert client.get(expense_url, headers=theirs).status_code == 404
    assert client.get(expense_url, headers=yours).json()["version"] == 1
