"""Queue, worker, editor-action and adoption read boundaries for W8."""

from typing import Callable, Literal, Mapping, Protocol

from pydantic import Field, JsonValue

from .models import Action, Comparison, Manifest, Model, Plan, Ref, Route, SearchRequest, Versions
from .ports import CandidateSource, Feasibility, Pricing, RoadSource
from .search import solve
from .snapshot import InputsExpired, fingerprint, freeze_roads, normalize_inputs, prepare


JOB_KIND = "optimization.compare.v1"


class IdempotencyConflict(ValueError):
    pass


class ExpenseVersionChanged(ValueError):
    pass


class ResultMissing(LookupError):
    pass


class Submission(Model):
    request_fingerprint: str
    snapshot_id: str
    manifest: Manifest


class Record(Model):
    id: str
    status: Literal["queued", "running", "completed", "failed"]
    submission: Submission
    comparison: Comparison | None = None
    failure_code: str | None = None


class JobView(Model):
    id: str
    status: Literal["queued", "running", "completed", "failed"]
    snapshot_id: str
    comparison: Comparison | None = None
    failure_code: str | None = None
    manifest: Manifest = Field(exclude=True)


class AdoptionCandidate(Model):
    job_id: str
    snapshot_id: str
    route: Route
    manifest: Manifest


class Queue(Protocol):
    def find(self, principal_id: str, idempotency_key: str) -> Record | None:
        """Lookup by owner, JOB_KIND and idempotency key."""
        ...

    def enqueue(self, principal_id: str, idempotency_key: str, submission: Submission) -> Record:
        """Atomically insert or return the winning existing row for owner, kind and key."""
        ...

    def get(self, principal_id: str, job_id: str) -> Record | None:
        """Return only an owned row of JOB_KIND, including its frozen payload."""
        ...


def _view(record: Record) -> JobView:
    return JobView(id=record.id, status=record.status, snapshot_id=record.submission.snapshot_id,
                   comparison=record.comparison, failure_code=record.failure_code,
                   manifest=record.submission.manifest)


class OptimizationJobs:
    def __init__(self, queue: Queue, catalog: CandidateSource, roads: RoadSource, feasibility: Feasibility):
        self.queue = queue
        self.catalog = catalog
        self.roads = roads
        self.feasibility = feasibility

    def submit(self, principal_id: str, key: str, request: SearchRequest) -> JobView:
        request_id = fingerprint(request)
        record = self.queue.find(principal_id, key)
        if record is None:
            inputs = normalize_inputs(self.catalog.capture(principal_id, request, request.explicit_refs))
            if request.expected_expense_version is not None and inputs.versions.expense_version != request.expected_expense_version:
                raise ExpenseVersionChanged("The requested expense revision is no longer current. Refresh the comparison inputs.")
            graph = prepare(request, inputs, self.feasibility)
            manifest = freeze_roads(request, inputs, graph, self.roads)
            record = self.queue.enqueue(principal_id, key, Submission(request_fingerprint=request_id,
                                                                     snapshot_id=fingerprint(manifest),
                                                                     manifest=manifest))
        if record.submission.request_fingerprint != request_id:
            raise IdempotencyConflict("The idempotency key belongs to a different optimization request.")
        return _view(record)

    def status(self, principal_id: str, job_id: str) -> JobView:
        record = self.queue.get(principal_id, job_id)
        if record is None:
            raise ResultMissing(job_id)
        return _view(record)

    def adoption_candidate(self, principal_id: str, job_id: str, result_id: str) -> AdoptionCandidate:
        record = self.queue.get(principal_id, job_id)
        if record is not None and record.status == "completed" and record.comparison is not None:
            manifest = record.submission.manifest
            snapshot_id = fingerprint(manifest)
            if snapshot_id != record.comparison.snapshot_id:
                raise InputsExpired("the retained result does not match its pinned snapshot")
            for route in record.comparison.results:
                if route.id == result_id:
                    return AdoptionCandidate(job_id=job_id, snapshot_id=snapshot_id, route=route, manifest=manifest)
        raise ResultMissing(result_id)


class LeaseJob(Protocol):
    payload: Mapping[str, JsonValue]


class Lease(Protocol):
    job: LeaseJob


def create_job_handler(
    feasibility: Feasibility, pricing: Pricing, supports: Callable[[Versions], bool],
) -> Callable[[Lease], dict]:
    """Build a W0 lease handler. The runner owns fencing, retries and publication."""
    def run(lease: Lease) -> dict:
        submission = Submission.model_validate(dict(lease.job.payload))
        if fingerprint(submission.manifest) != submission.snapshot_id:
            raise InputsExpired("the retained optimization manifest changed")
        if not supports(submission.manifest.inputs.versions):
            raise InputsExpired("the pinned validator, pricing or authorized inputs are unavailable")
        comparison = solve(submission.manifest, feasibility, pricing)
        return comparison.model_dump(mode="json", by_alias=True)

    return run


def branch_request(original: SearchRequest, draft_plan: Plan, action: Action,
                   current_refs: tuple[Ref, ...] | None = None) -> SearchRequest:
    """Prepare W6 editor actions without mutating the original search or the draft."""
    if action == "explore":
        if original.plan.draft is not None:
            raise ValueError("explore requires the original search without draft context")
        plan = Plan.model_validate({**original.plan.model_dump(), "action": "explore"})
    elif action in ("improve", "find_more"):
        ordered = draft_plan.ordered_refs if current_refs is None else current_refs
        plan = Plan.model_validate({**draft_plan.model_dump(), "action": action,
                                    "locked_refs": ordered if action == "find_more" else ()})
    else:
        raise ValueError("expected an editor search action")
    return SearchRequest(plan=plan, objective=original.objective, limits=original.limits)
