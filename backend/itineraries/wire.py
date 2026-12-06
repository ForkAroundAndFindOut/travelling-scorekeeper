"""Adapters between editable partial drafts and the W0 v1 wire models."""

from pydantic import ValidationError

from contracts.v1.common import TimeWindow
from contracts.v1.planning import FixedCommitment, PlanInput, Policy, RoutePoint

from .model import Json, invalid, ref_key


def validate_parts(plan: Json):
    checks = [("policy", Policy, plan["policy"])]
    if plan.get("origin") is not None:
        checks.append(("origin", RoutePoint, plan["origin"]))
    availability = plan.get("availability")
    if isinstance(availability, dict) and {"fromUtc", "untilUtc"} <= availability.keys():
        checks.append(("availability", TimeWindow, availability))
    checks.extend(("fixedCommitments", FixedCommitment, fixed) for fixed in plan["fixedCommitments"])
    for field, model, value in checks:
        try:
            model.model_validate(value)
        except ValidationError as error:
            raise invalid(error.errors()[0]["msg"], field) from None
    # Manual overrides live in the draft. Only honor them for their selected, directed adjacency.
    overrides = plan.get("travelOverrides", [])
    if not isinstance(overrides, list):
        raise invalid("Use a list of manual legs.", "travelOverrides")
    identities = [ref_key(ref) for ref in plan["orderedRefs"]]
    permitted = set(zip([None, *identities], identities))
    used = set()
    for leg in overrides:
        if not isinstance(leg, dict):
            raise invalid("Use a manual leg object.", "travelOverrides")
        previous = ref_key(leg["fromRef"]) if leg.get("fromRef") is not None else None
        following = ref_key(leg.get("toRef"))
        duration = leg.get("durationSeconds")
        amount = leg.get("costCents")
        if (previous, following) not in permitted or following in used:
            raise invalid("Manual legs require distinct adjacent stops.", "travelOverrides")
        if type(duration) is not int or duration <= 0 or (amount is not None and (type(amount) is not int or amount < 0)):
            raise invalid("Manual legs require positive whole seconds and optional nonnegative cents.", "travelOverrides")
        used.add(following)


def v1_input(plan: Json) -> PlanInput:
    """Require a complete plan before calling a port that consumes W0 PlanInput."""
    data = {key: value for key, value in plan.items() if key not in {"departureUtc", "travelOverrides"}}
    return PlanInput.model_validate(data)


def draft_fields(view: Json) -> Json:
    approved, assessment = view["approved"], view["assessment"]
    return {
        **view,
        "name": view["title"], "input": {key: value for key, value in view["plan"].items()
                                        if key not in {"departureUtc", "travelOverrides"}},
        "travelOverrides": view.get("roadOverrides", []),
        "assumptions": (approved.get("snapshot") or {}).get("assumptions", []),
        "lastValidation": assessment.get("validation"), "lastLedger": assessment.get("ledger"),
    }


def review_fields(view: Json) -> Json:
    original, current = view["approved"], view["assessment"]
    return {
        **draft_fields(view), "revision": view["version"],
        "approvedSnapshot": original["pins"], "approvedValidation": original.get("validation"),
        "approvedLedger": original.get("ledger"), "assessmentStatus": current["freshness"],
        "assessedAt": current["assessmentTime"], "currentValidation": current.get("validation"),
        "currentLedger": current.get("ledger"),
    }
