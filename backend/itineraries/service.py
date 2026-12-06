"""W6 application service and injectable integration ports."""

import base64
import json
from dataclasses import dataclass
from typing import Callable, Protocol
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .model import (
    Json, Problem, clone, encode, fingerprint, instant, invalid, plan_for_save, referenced_assignments,
    referenced_events, ref_key, utc_now,
)
from .repository import Repository, Transaction, require_version
from .wire import validate_parts


@dataclass(frozen=True)
class Frozen:
    """Serializable inputs captured under the dependency fence."""

    pins: Json
    facts: Json
    dependencies: dict[str, list[str]]

    @property
    def signature(self) -> str:
        return fingerprint(self.pins)


class Assessor(Protocol):
    def freeze(self, tx: Transaction, owner: str, revision: Json) -> Frozen:
        """Read and fence all dependency versions on the same database transaction."""
        ...

    def assess(self, revision: Json, frozen: Frozen) -> Json:
        """Build validation, ledger and rights-filtered approved snapshot from frozen inputs."""
        ...


class ResultReader(Protocol):
    def __call__(self, tx: Transaction, owner: str, job_id: str, result_id: str) -> Json:
        """Read a principal-scoped immutable result or raise Problem with status 404."""
        ...


class Itineraries:
    def __init__(
        self,
        repository: Repository,
        assessor: Assessor,
        *,
        enqueue: Callable[[Transaction, Json], None] | None = None,
        results: ResultReader | None = None,
        optimize: Callable[[Transaction, str, Json], Json] | None = None,
        clock: Callable[[], str] = utc_now,
    ):
        self.repository = repository
        self.assessor = assessor
        self.enqueue = enqueue
        self.results = results
        self.optimize = optimize
        self.clock = clock

    def _retry(self, tx: Transaction, owner: str, scope: str, key: str | None, request: Json, run) -> Json:
        if key is None:
            return run()
        if not key.strip() or len(key) > 200:
            raise invalid("Provide an idempotency key of 1–200 characters.", "idempotencyKey")
        signature = fingerprint(request)
        rows = tx.rows(
            "SELECT signature, response FROM w6_operation WHERE owner_id = ? AND scope = ? AND operation_key = ?",
            owner, scope, key,
        )
        if rows:
            if rows[0][0] != signature:
                raise Problem(409, "IDEMPOTENCY_CONFLICT", "This key was already used for another request.")
            return json.loads(rows[0][1])
        response = run()
        tx.write("INSERT INTO w6_operation VALUES (?, ?, ?, ?, ?)", owner, scope, key, signature, encode(response))
        return response

    def _review(self, tx: Transaction, owner: str, draft: str, revision: int) -> Json:
        rows = tx.rows(
            "SELECT body, generation, assessment FROM w6_revision WHERE owner_id = ? AND draft_id = ? AND revision = ?",
            owner, draft, revision,
        )
        if not rows:
            raise Problem(404, "ITINERARY_REVISION_NOT_FOUND", "The itinerary revision was not found.")
        raw, generation, assessment = rows[0]
        view = json.loads(raw)
        view["assessment"] = json.loads(assessment) if assessment else None
        view["assessmentGeneration"] = generation
        view["reviewToken"] = fingerprint([owner, draft, revision, raw, generation, assessment])
        return view

    def _queue(self, tx: Transaction, owner: str, draft: str, revision: int, reason: str) -> Json:
        view = self._review(tx, owner, draft, revision)
        generation = view["assessmentGeneration"] + 1
        previous = view["assessment"] or {}
        if previous.get("status") == "pending":
            previous = previous.get("previous") or {}
        pending = {"status": "pending", "freshness": "stale" if previous else "pending",
                   "reason": reason, "assessmentTime": self.clock(), "previous": previous or None}
        tx.write(
            "UPDATE w6_revision SET generation = ?, assessment = ? WHERE owner_id = ? AND draft_id = ? AND revision = ?",
            generation, encode(pending), owner, draft, revision,
        )
        job = {"ownerId": owner, "draftId": draft, "revision": revision, "generation": generation}
        if self.enqueue:
            self.enqueue(tx, job)
        return job

    def _write_revision(
        self, tx: Transaction, owner: str, draft: str, version: int, data: Json, approved: Json | None = None,
    ) -> Json:
        plan = plan_for_save(data.get("plan", {}))
        validate_parts(plan)
        for field in ("availabilityFromUtc", "availabilityUntilUtc", "departureUtc"):
            if plan.get(field) is not None:
                instant(plan[field], field)
        availability = plan.get("availability")
        if availability is not None and not isinstance(availability, dict):
            raise invalid("Use a UTC availability window.", "availability")
        availability = availability or {}
        start, end = availability.get("fromUtc"), availability.get("untilUtc")
        if start is not None:
            instant(start, "availability.fromUtc")
        if end is not None:
            instant(end, "availability.untilUtc")
        if start and end and instant(start, "availabilityFromUtc") >= instant(end, "availabilityUntilUtc"):
            raise invalid("Availability must end after it starts.", "availability.untilUtc")
        if plan.get("planningTimeZone") is not None:
            try:
                ZoneInfo(plan["planningTimeZone"])
            except (ZoneInfoNotFoundError, ValueError, TypeError):
                raise invalid("Use an IANA time zone.", "planningTimeZone") from None
        title = data.get("title", "Untitled route")
        if not isinstance(title, str) or not title.strip() or len(title) > 160:
            raise invalid("Enter a title of 1–160 characters.", "title")
        edited = self.clock()
        value = {
            "id": draft, "ownerId": owner, "version": version, "title": title.strip(), "updatedAt": edited,
            "plan": plan, "expenses": data.get("expenses", []), "adoptedFrom": data.get("adoptedFrom"),
            "approved": approved,
        }
        frozen = self.assessor.freeze(tx, owner, value)
        if approved is None:
            value["approved"] = {
                "snapshot": frozen.facts.get("snapshot", {}), "pins": frozen.pins,
                "validation": None, "ledger": None, "freshness": "pending", "assessmentTime": None,
            }
        if version == 1:
            tx.write("INSERT INTO w6_draft VALUES (?, ?, ?, ?, ?)", owner, draft, version, value["title"], edited)
        else:
            tx.write(
                "UPDATE w6_draft SET head = ?, title = ?, updated_at = ? WHERE owner_id = ? AND draft_id = ?",
                version, value["title"], edited, owner, draft,
            )
        tx.write(
            "INSERT INTO w6_revision (owner_id, draft_id, revision, body, finalized) VALUES (?, ?, ?, ?, ?)",
            owner, draft, version, encode(value), int(approved is not None),
        )
        self._index(tx, owner, draft, version, {"event": sorted(referenced_events(plan))})
        self._index(tx, owner, draft, version, {
            "assignment": sorted(encode(ref) for ref in referenced_assignments(plan)),
            "expense": [line["lineId"] for line in value["expenses"]],
        })
        if plan.get("profileId"):
            self._index(tx, owner, draft, version, {"profile": [plan["profileId"]]})
        self._index(tx, owner, draft, version, frozen.dependencies)
        self._queue(tx, owner, draft, version, "draft_saved")
        return self._review(tx, owner, draft, version)

    @staticmethod
    def _index(tx: Transaction, owner: str, draft: str, version: int, dependencies: dict[str, list[str]]):
        for kind, references in dependencies.items():
            for reference in references:
                tx.write(
                    "INSERT INTO w6_dependency VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                    owner, draft, version, kind, reference,
                )

    def create(self, owner: str, data: Json, key: str | None = None) -> Json:
        with self.repository.transaction(owner=owner) as tx:
            return self._retry(tx, owner, "create", key, data, lambda: self._write_revision(
                tx, owner, str(uuid4()), 1, {"plan": data.get("plan", {}), "title": data.get("title", "Untitled route")},
            ))

    def patch(self, owner: str, draft: str, version: int, changes: Json, key: str | None = None) -> Json:
        with self.repository.transaction(owner=owner) as tx:
            def write():
                require_version(tx.own_head(owner, draft), version)
                old = self._review(tx, owner, draft, version)
                if "plan" in changes:
                    old["plan"] = changes["plan"]
                if "title" in changes:
                    old["title"] = changes["title"]
                return self._write_revision(tx, owner, draft, version + 1, old)

            return self._retry(tx, owner, f"patch/{draft}", key, {"version": version, "changes": changes}, write)

    def get(self, owner: str, draft: str, revision: int | None = None) -> Json:
        with self.repository.transaction() as tx:
            head = tx.own_head(owner, draft)
            view = self._review(tx, owner, draft, head if revision is None else revision)
            return self._current_view(view, self.assessor.freeze(tx, owner, view), permissions=False)

    def _current_view(self, view: Json, frozen: Frozen, *, permissions: bool) -> Json:
        assessment = view["assessment"]
        if assessment["status"] == "complete" and assessment["pins"] != frozen.pins:
            view["assessment"] = {**assessment, "status": "stale", "freshness": "stale"}
        view["reviewRequired"] = view["approved"]["pins"] != frozen.pins
        view["reviewToken"] = fingerprint([
            view["reviewToken"], frozen.signature, frozen.facts.get("exportPermissions", {}),
        ])
        if permissions:
            view["exportPermissions"] = frozen.facts.get("exportPermissions", {})
        return view

    def revisions(self, owner: str, draft: str) -> list[Json]:
        with self.repository.transaction() as tx:
            tx.own_head(owner, draft)
            rows = tx.rows(
                "SELECT revision, body, assessment FROM w6_revision WHERE owner_id = ? AND draft_id = ? ORDER BY revision DESC",
                owner, draft,
            )
            return [
                {"revision": version, "title": body["title"], "updatedAt": body["updatedAt"],
                 "assessmentStatus": json.loads(assessment)["status"] if assessment else "pending"}
                for version, raw, assessment in rows
                for body in [json.loads(raw)]
            ]

    def library(self, owner: str, limit: int, cursor: str | None) -> Json:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise invalid("Page size must be between 1 and 100.", "limit")
        params: tuple = ()
        bounds = ""
        if cursor is not None:
            try:
                at, draft = json.loads(base64.urlsafe_b64decode(cursor))
                instant(at, "cursor")
                if not isinstance(draft, str) or not draft:
                    raise ValueError()
            except (ValueError, TypeError, Problem):
                raise invalid("The itinerary cursor is invalid.", "cursor") from None
            bounds = " AND (updated_at < ? OR (updated_at = ? AND draft_id < ?))"
            params = at, at, draft
        with self.repository.transaction() as tx:
            rows = tx.rows(
                "SELECT draft_id, head, title, updated_at FROM w6_draft WHERE owner_id = ?" + bounds +
                " ORDER BY updated_at DESC, draft_id DESC LIMIT ?", owner, *params, limit + 1,
            )
        token = None
        if len(rows) > limit:
            token = base64.urlsafe_b64encode(encode([rows[limit - 1][3], rows[limit - 1][0]]).encode()).decode()
        return {
            "items": [{"id": draft, "version": head, "title": title, "updatedAt": updated}
                      for draft, head, title, updated in rows[:limit]],
            "nextCursor": token,
        }

    def request_validation(self, owner: str, draft: str, version: int, key: str | None = None) -> Json:
        with self.repository.transaction(owner=owner) as tx:
            def queue():
                require_version(tx.own_head(owner, draft), version)
                return self._queue(tx, owner, draft, version, "recalculated")

            return self._retry(tx, owner, f"validate/{draft}", key, {"version": version}, queue)

    def assess_job(self, job: Json) -> Json:
        """Execute a fixture job without the platform lease runner."""
        prepared = self.prepare_assessment(job)
        with self.repository.transaction(owner=job["ownerId"]) as tx:
            return self.publish_assessment(tx, job, prepared)

    def prepare_assessment(self, job: Json) -> tuple[Frozen, Json] | None:
        owner, draft, revision, generation = (job[k] for k in ("ownerId", "draftId", "revision", "generation"))
        with self.repository.transaction(owner=owner) as tx:
            view = self._review(tx, owner, draft, revision)
            if not self._pending(view, generation):
                return None
            frozen = self.assessor.freeze(tx, owner, view)
        return frozen, clone(self.assessor.assess(view, frozen))

    def publish_assessment(self, tx: Transaction, job: Json, prepared: tuple[Frozen, Json] | None) -> Json:
        owner, draft, revision, generation = (job[k] for k in ("ownerId", "draftId", "revision", "generation"))
        latest = self._review(tx, owner, draft, revision)
        if prepared is None or not self._pending(latest, generation):
            return {"status": "superseded"}
        frozen, result = prepared
        current = self.assessor.freeze(tx, owner, latest)
        if current.signature != frozen.signature:
            return {"status": "inputs_changed",
                    "nextJob": self._queue(tx, owner, draft, revision, "dependencies_changed")}
        self._index(tx, owner, draft, revision, frozen.dependencies)
        result = {**result, "status": "complete", "pins": frozen.pins, "assessmentTime": self.clock()}
        result.setdefault("snapshot", frozen.facts.get("snapshot", {}))
        result.setdefault("freshness", "current")
        if latest["approved"]["pins"] == frozen.pins:
            original = {field: result.get(field) for field in (
                "snapshot", "pins", "validation", "ledger", "freshness", "assessmentTime",
            )}
            stored = {k: v for k, v in latest.items()
                      if k not in {"assessment", "assessmentGeneration", "reviewToken"}}
            stored["approved"] = original
            tx.write(
                "UPDATE w6_revision SET body = ?, finalized = 1 WHERE owner_id = ? AND draft_id = ?"
                " AND revision = ? AND finalized = 0",
                encode(stored), owner, draft, revision,
            )
        tx.write(
            "UPDATE w6_revision SET assessment = ? WHERE owner_id = ? AND draft_id = ? AND revision = ?",
            encode(result), owner, draft, revision,
        )
        return {"status": "complete", "revision": revision, "generation": generation}

    @staticmethod
    def _pending(view: Json, generation: int) -> bool:
        return view["assessmentGeneration"] == generation and view["assessment"]["status"] == "pending"

    def catalog_change(self, change: Json, *, transaction: Transaction | None = None) -> list[Json]:
        """Enqueue affected assessments with SQL-only effects inside the platform outbox."""
        if transaction is not None:
            return self._catalog_change(transaction, change)
        with self.repository.transaction() as tx:
            return self._catalog_change(tx, change)

    def _catalog_change(self, tx: Transaction, change: Json) -> list[Json]:
        references = {
            "event": [change["eventId"]] if change.get("eventId") else [],
            "venue": [change["venueId"]] if change.get("venueId") else [],
        }
        hits: set[tuple[str, str, int]] = set()
        for kind, ids in references.items():
            for identifier in ids:
                hits.update(tx.rows(
                    "SELECT owner_id, draft_id, revision FROM w6_dependency WHERE kind = ? AND reference = ?",
                    kind, identifier,
                ))
        return self._queue_noticed(tx, change, hits, "catalog_changed")

    def finance_change(self, change: Json, *, transaction: Transaction) -> list[Json]:
        owner = change.get("ownerId")
        if not isinstance(owner, str) or not owner:
            raise ValueError("A finance change must identify its principal.")
        kind, identifier = change.get("resourceKind"), change.get("resourceId")
        if kind not in {"profile", "assignment", "expense"} or not isinstance(identifier, str) or not identifier:
            raise ValueError("A finance change requires a profile, assignment or expense identifier.")
        if kind == "assignment":
            key = json.loads(identifier)
            if not isinstance(key, list) or len(key) != 2:
                raise ValueError("An assignment change requires an event and nullable session ID.")
            identifier = encode(ref_key({"eventId": key[0], "sessionId": key[1]}))
        hits = set(transaction.rows(
            "SELECT owner_id, draft_id, revision FROM w6_dependency"
            " WHERE owner_id = ? AND kind = ? AND reference = ?", owner, kind, identifier,
        ))
        # A newly added private expense may not yet appear in any revision's dependency index.
        if kind == "expense" and not hits:
            hits.update(transaction.rows("SELECT owner_id, draft_id, revision FROM w6_revision WHERE owner_id = ?", owner))
        return self._queue_noticed(transaction, change, hits, "finance_changed")

    def _queue_noticed(
        self, tx: Transaction, change: Json, hits: set[tuple[str, str, int]], reason: str,
    ) -> list[Json]:
        jobs = []
        for owner in sorted({owner for owner, _, _ in hits}):
            tx.lock_owner(owner)
        for owner, draft, revision in sorted(hits):
            scope = f"{reason}/{draft}/{revision}"
            existing = tx.rows(
                "SELECT 1 FROM w6_operation WHERE owner_id = ? AND scope = ? AND operation_key = ?",
                owner, scope, change["dedupeId"],
            )
            if not existing:
                jobs.append(self._retry(
                    tx, owner, scope, change["dedupeId"], change,
                    lambda: self._queue(tx, owner, draft, revision, reason),
                ))
        return jobs

    def _adoption(self, tx: Transaction, owner: str, request: Json) -> tuple[Json, Json]:
        if self.results is None:
            raise Problem(503, "OPTIMIZATION_RESULTS_UNAVAILABLE", "The result reader is unavailable.")
        target = request.get("targetDraftId")
        current_version = tx.own_head(owner, target) if target else None
        current = self._review(tx, owner, target, current_version) if target else None
        result = clone(self.results(tx, owner, request["jobId"], request["resultId"]))
        plan = plan_for_save(result["plan"])
        changes = []
        blockers = []
        if current:
            current_plan = current["plan"]
            old_selection, new_selection = current_plan["selections"], plan["selections"]
            for group in ("required", "excluded"):
                missing = {ref_key(ref) for ref in old_selection[group]} - {ref_key(ref) for ref in new_selection[group]}
                if missing:
                    blockers.append({"field": f"selections.{group}", "reason": "locked_selection_changed"})
            final = old_selection["finalRef"]
            if final and (not new_selection["finalRef"] or ref_key(new_selection["finalRef"]) != ref_key(final)):
                blockers.append({"field": "selections.finalRef", "reason": "terminal_changed"})
            if any(entry.get("locked", True) and entry not in plan["fixedCommitments"]
                   for entry in current_plan["fixedCommitments"]):
                blockers.append({"field": "fixedCommitments", "reason": "fixed_travel_changed"})
            if current_plan["orderedRefs"] != plan["orderedRefs"]:
                changes.append({"field": "orderedRefs", "from": current_plan["orderedRefs"], "to": plan["orderedRefs"]})
        draft_data = {
            "plan": plan, "title": current["title"] if current else result.get("title", "Suggested route"),
            "expenses": current["expenses"] if current else result.get("expenses", []),
            "adoptedFrom": {"jobId": request["jobId"], "resultId": request["resultId"],
                            "originatingDraftVersion": result.get("originatingDraftVersion")},
        }
        frozen = self.assessor.freeze(tx, owner, draft_data)
        old_pins = result.get("pins", {})
        for field in sorted(old_pins.keys() | frozen.pins.keys()):
            if old_pins.get(field) != frozen.pins.get(field):
                changes.append({"field": field, "from": old_pins.get(field), "to": frozen.pins.get(field)})
        preview = {
            **draft_data["adoptedFrom"], "targetDraftId": target, "currentDraftVersion": current_version,
            "changes": changes, "blockers": blockers, "orderedRefs": plan["orderedRefs"],
            "previewFingerprint": fingerprint([owner, target, current_version, result, frozen.signature]),
        }
        return preview, draft_data

    def adopt_preview(self, owner: str, request: Json) -> Json:
        with self.repository.transaction(owner=owner) as tx:
            return self._adoption(tx, owner, request)[0]

    def adopt(self, owner: str, request: Json) -> Json:
        with self.repository.transaction(owner=owner) as tx:
            def write():
                preview, data = self._adoption(tx, owner, request)
                version = preview["currentDraftVersion"]
                if (version != request.get("expectedDraftVersion")
                    or preview["previewFingerprint"] != request["previewFingerprint"] or preview["blockers"]):
                    raise Problem(409, "ADOPTION_REVIEW_CHANGED", "Review the updated adoption preview.", preview=preview)
                identifier = preview["targetDraftId"] or str(uuid4())
                return self._write_revision(tx, owner, identifier, (version or 0) + 1, data)

            return self._retry(tx, owner, "adopt", request["idempotencyKey"], request, write)

    def expense(self, owner: str, draft: str, version: int, expense: Json, key: str | None = None) -> Json:
        line_id = expense.get("lineId")
        cents = expense.get("amountCents")
        if not isinstance(line_id, str) or not line_id:
            raise invalid("The expense requires a line ID.", "lineId")
        if type(cents) is not int or cents < 0:
            raise invalid("Use a nonnegative integer number of cents.", "amountCents")
        if expense.get("status") not in {"forecast", "actual"}:
            raise invalid("Choose forecast or actual.", "status")
        with self.repository.transaction(owner=owner) as tx:
            def write():
                require_version(tx.own_head(owner, draft), version)
                view = self._review(tx, owner, draft, version)
                ref = expense.get("assignmentRef")
                if ref is not None and ref_key(ref) not in {ref_key(item) for item in view["plan"]["orderedRefs"]}:
                    raise invalid("Choose an assignment on the route.", "assignmentRef")
                view["expenses"] = [line for line in view["expenses"] if line["lineId"] != line_id] + [expense]
                return self._write_revision(tx, owner, draft, version + 1, view)

            return self._retry(tx, owner, f"expense/{draft}", key, {"version": version, "expense": expense}, write)

    def improve(self, owner: str, draft: str, version: int, action: str, key: str | None = None) -> Json:
        if self.optimize is None:
            raise Problem(503, "OPTIMIZATION_UNAVAILABLE", "The optimization worker is unavailable.")
        if action not in {"improve", "find_more", "explore"}:
            raise invalid("Choose a supported optimization action.", "action")
        with self.repository.transaction(owner=owner) as tx:
            def submit():
                require_version(tx.own_head(owner, draft), version)
                view = self._review(tx, owner, draft, version)
                if action == "explore" and not view["adoptedFrom"]:
                    raise Problem(409, "ORIGINAL_SEARCH_REQUIRED", "Open the comparison that started this route.")
                plan = clone(view["plan"])
                plan["action"] = action
                plan["lockedRefs"] = []
                if action == "find_more":
                    plan["lockedRefs"] = clone(plan["orderedRefs"])
                plan.update({"draftId": draft, "draftVersion": version})
                return self.optimize(tx, owner, {
                    "draftId": draft, "draftVersion": version, "action": action,
                    "plan": None if action == "explore" else plan,
                    "expenses": view["expenses"], "adoptedFrom": view["adoptedFrom"], "objective": "compare",
                    "idempotencyKey": key,
                })

            return self._retry(tx, owner, f"improve/{draft}", key, {"version": version, "action": action}, submit)

    def _reviewed(self, view: Json, token: str):
        if view["reviewToken"] != token:
            raise Problem(409, "EXPORT_REVIEW_CHANGED", "The assessment has changed. Review the revision again.")

    def approve(self, owner: str, draft: str, version: int, token: str, key: str | None = None) -> Json:
        with self.repository.transaction(owner=owner) as tx:
            def write():
                require_version(tx.own_head(owner, draft), version)
                view = self._review(tx, owner, draft, version)
                frozen = self.assessor.freeze(tx, owner, view)
                self._current_view(view, frozen, permissions=False)
                self._reviewed(view, token)
                assessment = view["assessment"]
                if assessment["status"] != "complete":
                    raise Problem(409, "EXPORT_REVIEW_CHANGED", "The assessment has changed. Review the revision again.")
                approved = {key: value for key, value in assessment.items() if key != "status"}
                return self._write_revision(tx, owner, draft, version + 1, view, approved=approved)

            return self._retry(tx, owner, f"approve/{draft}", key, {"version": version, "token": token}, write)

    def reviewed_export(self, owner: str, draft: str, revision: int, token: str) -> Json:
        with self.repository.transaction(owner=owner) as tx:
            tx.own_head(owner, draft)
            try:
                view = self._review(tx, owner, draft, revision)
            except Problem as exc:
                raise Problem(409, "EXPORT_REVIEW_CHANGED", "The reviewed revision is no longer available.") from exc
            # This rights projection is evaluated at download time, including for retained revisions.
            self._current_view(view, self.assessor.freeze(tx, owner, view), permissions=True)
            self._reviewed(view, token)
            return view
