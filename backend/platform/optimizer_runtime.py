from backend.finance.models import CostBasis, Expense, ExpenseKind
from backend.finance.repository import FinanceNotFound
from backend.itineraries.model import Problem
from backend.optimization.jobs import ResultMissing
from backend.optimization.models import Limits
from backend.optimization.snapshot import InputsExpired
from backend.optimization.wire import SubmitRequest, from_wire_request, to_plan_input, to_wire_job

from .itinerary_assessor import canonical_plan, parking_id, wire


def optimization_finance(repository, *, fixture):
    def freeze(owner, request, refs):
        profile_id = request.plan.profile_id or "default"
        expenses = tuple(
            Expense(parking_id(ref), ExpenseKind.PARKING, CostBasis.FORECAST,
                    0 if fixture else None, assignment_ref=ref,
                    reason=None if fixture else "Parking cost has not been verified")
            for ref in refs
        )
        try:
            return repository.freeze(owner, profile_id, refs, [item.expense_id for item in expenses],
                                     baseline_expenses=expenses)
        except FinanceNotFound as error:
            raise InputsExpired("Save a compensation profile before comparing routes") from error

    return freeze


def itinerary_results(optimizer):
    def read(_tx, owner, job_id, result_id):
        try:
            candidate = optimizer.adoption_candidate(owner, job_id, result_id)
            view = to_wire_job(optimizer.status(owner, job_id))
        except ResultMissing as error:
            raise Problem(404, "OPTIMIZATION_RESULT_NOT_FOUND", "The suggestion was not found.") from error
        route = candidate.route
        request = candidate.manifest.request
        plan = to_plan_input(request.plan, route.ordered_refs)
        snapshot = view.snapshot
        pins = wire(snapshot)
        return {"plan": wire(plan), "pins": {name: pins[name] for name in (
            "schemaVersion", "networkVersion", "validatorVersion", "financeVersion", "eventRevisions", "pointVersions",
        )}, "title": "Suggested route",
            "originatingDraftVersion": request.plan.draft.version if request.plan.draft else None}

    return read


def itinerary_search(optimizer):
    def search(_tx, owner, request):
        try:
            if request["action"] == "explore":
                original = optimizer.status(owner, request["adoptedFrom"]["jobId"])
                source = wire(to_plan_input(original.manifest.request.plan))
                source.update(action="explore", draftId=None, draftVersion=None, lockedRefs=[])
            else:
                source = request["plan"]
            plan = canonical_plan(source)
            if plan is None:
                raise ValueError("Set origin and availability")
            body = SubmitRequest(input=plan, objective="compare", idempotency_key=request["idempotencyKey"])
            normalized = from_wire_request(body, Limits())
            return wire(to_wire_job(optimizer.submit(owner, body.idempotency_key, normalized)))
        except (ValueError, ResultMissing, InputsExpired) as error:
            raise Problem(422, "INVALID_SEARCH", str(error)) from error

    return search
