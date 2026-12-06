"""Append-only finance records, scoped by the trusted principal on every query."""

import hashlib
import json
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Generic, TypeVar

from .models import AssignmentRef, AssignmentState, CostBasis, Expense, ProfileSnapshot, identity, whole
from .pricing import FINANCE_VERSION, assignment_key
from .wire import AssignmentTermsInput, ExpenseTermsInput, FrozenFinanceInput, ProfileTermsInput, to_wire

T = TypeVar("T")


class FinanceNotFound(LookupError):
    pass


class FinanceVersionConflict(ValueError):
    def __init__(self, current_version: int):
        self.current_version = current_version
        super().__init__("Finance inputs changed since they were read")


@dataclass(frozen=True)
class Versioned(Generic[T]):
    version: int
    value: T


@dataclass(frozen=True)
class FinanceChange:
    owner_id: str
    resource_kind: str
    resource_id: str
    version: int


@dataclass(frozen=True)
class FrozenFinance:
    profile: ProfileSnapshot
    assignment_states: tuple[AssignmentState, ...]
    expenses: tuple[Expense, ...]
    assignment_revisions: tuple[tuple[AssignmentRef, int], ...]
    expense_revisions: tuple[tuple[str, int], ...]
    finance_version: str = FINANCE_VERSION

    def to_payload(self) -> dict:
        return to_wire(self)

    @classmethod
    def from_payload(cls, payload: dict) -> "FrozenFinance":
        inputs = FrozenFinanceInput.model_validate(payload)
        if inputs.finance_version != FINANCE_VERSION:
            raise ValueError(f"Unsupported finance version {inputs.finance_version!r}")
        return cls(
            profile=inputs.profile.to_domain(inputs.profile.profile_id, inputs.profile.version),
            assignment_states=tuple(state.to_domain(state.assignment_ref.to_domain()) for state in inputs.assignment_states),
            expenses=tuple(expense.to_domain(expense.expense_id, expense.basis) for expense in inputs.expenses),
            assignment_revisions=tuple((ref.to_domain(), version) for ref, version in inputs.assignment_revisions),
            expense_revisions=inputs.expense_revisions,
        )

    @property
    def fingerprint(self) -> str:
        encoded = json.dumps(self.to_payload(), ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def _profile(profile_id: str, version: int, payload: dict) -> ProfileSnapshot:
    return ProfileTermsInput.model_validate(payload).to_domain(profile_id, version)


def _assignment(ref: AssignmentRef, payload: dict) -> AssignmentState:
    return AssignmentTermsInput.model_validate(payload).to_domain(ref)


def _expense(expense_id: str, payload: dict) -> tuple[Expense, ...]:
    return tuple(ExpenseTermsInput.model_validate(payload[basis.value]).to_domain(expense_id, basis)
                 for basis in CostBasis if basis.value in payload)


def _terms(record, *identity_fields) -> dict:
    payload = to_wire(record)
    for key in identity_fields:
        del payload[key]
    return payload


class SqlFinanceRepository:
    """Use W0's PostgreSQL DB-API connection factory and optional transactional outbox writer."""

    def __init__(self, connection_factory: Callable, *, placeholder: str = "%s",
                 on_change: Callable | None = None):
        if placeholder not in {"%s", "?"}:
            raise ValueError("Unsupported DB-API parameter style")
        self.connection_factory = connection_factory
        self.placeholder = placeholder
        self.on_change = on_change

    @contextmanager
    def _session(self):
        connection = self.connection_factory()
        cursor = connection.cursor()
        try:
            yield connection, cursor
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def _select(self, cursor, owner_id, kind, key, version=None):
        identity(owner_id)
        mark = self.placeholder
        query = ("SELECT version, payload FROM finance_revisions "
                 f"WHERE owner_id = {mark} AND resource_kind = {mark} AND resource_id = {mark}")
        values = (owner_id, kind, key)
        if version is not None:
            query += f" AND version = {mark}"
            values += (version,)
        cursor.execute(query + " ORDER BY version DESC LIMIT 1", values)
        found = cursor.fetchone()
        return (found[0], json.loads(found[1])) if found else (0, {})

    def _get(self, owner_id, kind, key, version=None):
        with self._session() as (_, cursor):
            revision, payload = self._select(cursor, owner_id, kind, key, version)
        if revision == 0:
            raise FinanceNotFound("Finance record not found")
        return revision, payload

    def _append(self, owner_id, kind, key, expected, update):
        whole(expected)
        with self._session() as (connection, cursor):
            latest, previous = self._select(cursor, owner_id, kind, key)
            if expected != latest:
                raise FinanceVersionConflict(latest)
            new_version = latest + 1
            payload = update(new_version, previous)
            marks = ", ".join([self.placeholder] * 5)
            cursor.execute(
                "INSERT INTO finance_revisions (owner_id, resource_kind, resource_id, version, payload) "
                f"VALUES ({marks}) ON CONFLICT (owner_id, resource_kind, resource_id, version) DO NOTHING",
                (owner_id, kind, key, new_version, json.dumps(payload, sort_keys=True, ensure_ascii=True)),
            )
            if cursor.rowcount != 1:
                current, _ = self._select(cursor, owner_id, kind, key)
                raise FinanceVersionConflict(current)
            if self.on_change is not None:
                self.on_change(connection, FinanceChange(owner_id, kind, key, new_version))
        return new_version, payload

    def get_profile(self, owner_id: str, profile_id: str, version: int | None = None) -> ProfileSnapshot:
        revision, payload = self._get(owner_id, "profile", profile_id, version)
        return _profile(profile_id, revision, payload)

    def save_profile(self, owner_id: str, profile_id: str, expected: int,
                     terms: ProfileTermsInput) -> ProfileSnapshot:
        def update(version, _previous):
            return _terms(terms.to_domain(profile_id, version), "profileId", "version")

        version, payload = self._append(owner_id, "profile", profile_id, expected, update)
        return _profile(profile_id, version, payload)

    def get_assignment(self, owner_id: str, ref: AssignmentRef,
                       version: int | None = None) -> Versioned[AssignmentState]:
        revision, payload = self._get(owner_id, "assignment", assignment_key(ref), version)
        return Versioned(revision, _assignment(ref, payload))

    def save_assignment(self, owner_id: str, ref: AssignmentRef, expected: int,
                        terms: AssignmentTermsInput) -> Versioned[AssignmentState]:
        def update(_version, _previous):
            return _terms(terms.to_domain(ref), "assignmentRef")

        revision, payload = self._append(owner_id, "assignment", assignment_key(ref), expected, update)
        return Versioned(revision, _assignment(ref, payload))

    def get_expense(self, owner_id: str, expense_id: str,
                    version: int | None = None) -> Versioned[tuple[Expense, ...]]:
        revision, payload = self._get(owner_id, "expense", expense_id, version)
        return Versioned(revision, _expense(expense_id, payload))

    def save_expense(self, owner_id: str, expense_id: str, expected: int, basis: CostBasis,
                     terms: ExpenseTermsInput) -> Versioned[tuple[Expense, ...]]:
        value = terms.to_domain(expense_id, basis)

        def update(_version, previous):
            for prior in _expense(expense_id, previous):
                if (prior.kind, prior.assignment_ref, prior.leg_id) != (value.kind, value.assignment_ref, value.leg_id):
                    raise ValueError("An expense keeps its kind and scope across revisions")
            return {**previous, basis.value: _terms(value, "expenseId", "basis")}

        revision, payload = self._append(owner_id, "expense", expense_id, expected, update)
        return Versioned(revision, _expense(expense_id, payload))

    def freeze(self, owner_id: str, profile_id: str, assignment_refs: Iterable[AssignmentRef],
               expense_ids: Iterable[str], *, baseline_expenses: Iterable[Expense] = ()) -> FrozenFinance:
        with self._session() as (_, cursor):
            def read_rows(query, *values):
                cursor.execute(query.replace("?", self.placeholder), values)
                return cursor.fetchall()

            return self.freeze_in_transaction(read_rows, owner_id, profile_id, assignment_refs, expense_ids,
                                              baseline_expenses=baseline_expenses)

    @staticmethod
    def freeze_in_transaction(read_rows: Callable, owner_id: str, profile_id: str,
                              assignment_refs: Iterable[AssignmentRef], expense_ids: Iterable[str], *,
                              baseline_expenses: Iterable[Expense] = ()) -> FrozenFinance:
        """Read all requested heads in the W6/W8 caller's transaction using its rows method."""
        identity(owner_id)
        refs = sorted(set(assignment_refs), key=assignment_key)
        combined = {}
        for expense in baseline_expenses:
            key = (expense.expense_id, expense.basis)
            if combined.setdefault(key, expense) != expense:
                raise ValueError(f"Conflicting baseline for expense {expense.expense_id!r}")
        ids = sorted(set(expense_ids) | {expense_id for expense_id, _basis in combined})
        keys = {"profile": [profile_id], "assignment": [assignment_key(ref) for ref in refs], "expense": ids}
        clauses = []
        values = [owner_id]
        for kind, resource_keys in keys.items():
            if resource_keys:
                marks = ", ".join(["?"] * len(resource_keys))
                clauses.append(f"(resource_kind = ? AND resource_id IN ({marks}))")
                values.extend([kind, *resource_keys])
        scope = " OR ".join(clauses)
        rows = read_rows(
            "SELECT resource_kind, resource_id, version, payload FROM ("
            "SELECT resource_kind, resource_id, version, payload, ROW_NUMBER() OVER ("
            "PARTITION BY resource_kind, resource_id ORDER BY version DESC) AS rank_no "
            f"FROM finance_revisions WHERE owner_id = ? AND ({scope})) AS revisions WHERE rank_no = 1",
            *values,
        )
        heads = {(kind, key): (rev, json.loads(data)) for kind, key, rev, data in rows}
        profile = heads.get(("profile", profile_id))
        if profile is None:
            raise FinanceNotFound("Finance record not found")
        states, state_revisions, expense_revisions = [], [], []
        for ref in refs:
            revision, payload = heads.get(("assignment", assignment_key(ref)), (0, {}))
            states.append(_assignment(ref, payload))
            state_revisions.append((ref, revision))
        for expense_id in ids:
            revision, payload = heads.get(("expense", expense_id), (0, {}))
            expense_revisions.append((expense_id, revision))
            for expense in _expense(expense_id, payload):
                current = combined.get((expense_id, CostBasis.FORECAST)) or combined.get((expense_id, CostBasis.ACTUAL))
                if current and (current.kind, current.assignment_ref, current.leg_id) != (
                    expense.kind, expense.assignment_ref, expense.leg_id,
                ):
                    raise ValueError("A private expense must match the supplied baseline scope")
                combined[(expense_id, expense.basis)] = expense
        return FrozenFinance(_profile(profile_id, *profile), tuple(states),
                             tuple(combined[key] for key in sorted(combined)),
                             tuple(state_revisions), tuple(expense_revisions))
