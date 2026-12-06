"""W6 aggregate validation and stable identifiers."""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any


Json = dict[str, Any]


class Problem(Exception):
    def __init__(self, status: int, code: str, message: str, **details: Any):
        super().__init__(message)
        self.status = status
        self.body = {"code": code, "message": message}
        if details:
            self.body["details"] = details


def encode(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value: Any) -> str:
    return hashlib.sha256(encode(value).encode()).hexdigest()


def clone(value: Any) -> Any:
    return json.loads(encode(value))


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def invalid(message: str, field: str) -> Problem:
    return Problem(422, "INVALID_ITINERARY", message, field=field)


def ref_key(ref: Json) -> tuple[str, str | None]:
    if not isinstance(ref, dict):
        raise invalid("An assignment reference must be an object.", "assignmentRef")
    event, session = ref.get("eventId"), ref.get("sessionId")
    if not isinstance(event, str) or not event or (session is not None and (
        not isinstance(session, str) or not session
    )):
        raise invalid("An assignment requires an event ID and an optional session ID.", "assignmentRef")
    return event, session


def instant(value: Any, field: str) -> datetime:
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if "T" not in value or at.utcoffset() != timedelta(0):
            raise ValueError()
    except (AttributeError, TypeError, ValueError):
        raise invalid("Use an RFC 3339 UTC instant.", field) from None
    return at


def plan_for_save(plan: Json) -> Json:
    if not isinstance(plan, dict):
        raise invalid("The plan must be an object.", "plan")
    plan = clone(plan)
    selections = plan.setdefault("selections", {})
    if not isinstance(selections, dict):
        raise invalid("Selections must be an object.", "selections")
    occupied: set[tuple[str, str | None]] = set()
    for name in ("required", "preferred", "excluded"):
        values = selections.setdefault(name, [])
        if not isinstance(values, list):
            raise invalid("Use an array of references.", f"selections.{name}")
        for ref in values:
            key = ref_key(ref)
            if key in occupied:
                raise invalid("A reference can occur only once across the lists.", "selections")
            occupied.add(key)
    ordered = plan.setdefault("orderedRefs", [])
    if not isinstance(ordered, list):
        raise invalid("Use an ordered array of references.", "orderedRefs")
    keys = [ref_key(ref) for ref in ordered]
    excluded = {ref_key(ref) for ref in selections["excluded"]}
    if len(set(keys)) != len(keys) or excluded.intersection(keys):
        raise invalid("Ordered references must be unique and cannot be excluded.", "orderedRefs")
    final = selections.setdefault("finalRef", None)
    if final is not None:
        final_key = ref_key(final)
        if final_key in excluded:
            raise invalid("A final assignment cannot be excluded.", "selections.finalRef")
        selections["preferred"] = [ref for ref in selections["preferred"] if ref_key(ref) != final_key]
        if final_key not in {ref_key(ref) for ref in selections["required"]}:
            selections["required"].append(final)
        plan["orderedRefs"] = [ref for ref in ordered if ref_key(ref) != final_key] + [final]
    policy = plan.setdefault("policy", {})
    if not isinstance(policy, dict):
        raise invalid("Policy must be an object.", "policy")
    for name, default, limit in (("maxDailyDriveHours", 12, 16), ("minimumRestHours", 8, None)):
        hours = policy.setdefault(name, default)
        if type(hours) is not int or hours < 1 or (limit is not None and hours > limit):
            raise invalid("Use a whole number of hours within the travel policy bounds.", f"policy.{name}")
    commitments = plan.setdefault("fixedCommitments", [])
    if not isinstance(commitments, list):
        raise invalid("Use an array of fixed commitments.", "fixedCommitments")
    commitment_ids = set()
    for entry in commitments:
        if not isinstance(entry, dict):
            raise invalid("A fixed commitment must be an object.", "fixedCommitments")
        identifier = entry.get("id")
        if not isinstance(identifier, str) or not identifier or identifier in commitment_ids:
            raise invalid("Fixed commitments require unique IDs.", "fixedCommitments")
        commitment_ids.add(identifier)
        if instant(entry.get("departureUtc"), "departureUtc") >= instant(entry.get("arrivalUtc"), "arrivalUtc"):
            raise invalid("Arrival must follow departure.", "fixedCommitments")
    return plan


def referenced_events(plan: Json) -> set[str]:
    return {key[0] for key in referenced_assignments(plan)}


def referenced_assignments(plan: Json) -> set[tuple[str, str | None]]:
    selections = plan["selections"]
    return {
        ref_key(ref)
        for ref in plan["orderedRefs"] + selections["required"] + selections["preferred"]
    }
