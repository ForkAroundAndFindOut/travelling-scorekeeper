"""Candidate admission and directed-road freezing."""

import hashlib
import json
from collections import defaultdict, deque
from dataclasses import dataclass

from .geography import cell, corridor_tier
from .models import (
    OBJECTIVE_POLICY, SEARCH_POLICY, TIE_POLICY, Candidate, Cell, FixedCommitment, Location, Manifest,
    Model, Reason, Ref, Rejected, Road, SearchRequest, SnapshotInputs,
)
from .ports import Anchor, Feasibility, RoadSource


class InputsExpired(ValueError):
    """A pinned version or an authorized retained input can no longer be served."""

    code = "OPTIMIZATION_INPUTS_EXPIRED"


def canonical_bytes(model: Model) -> bytes:
    return json.dumps(model.model_dump(mode="json", by_alias=True), sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def fingerprint(model: Model) -> str:
    return hashlib.sha256(canonical_bytes(model)).hexdigest()


def sorted_reasons(reasons) -> tuple[Reason, ...]:
    return tuple(sorted(set(reasons), key=canonical_bytes))


def _anchor_key(anchor: Anchor):
    if isinstance(anchor, FixedCommitment):
        return (anchor.start_utc, 0, (anchor.id, ""))
    return (anchor.start_utc, 1, anchor.ref.key)


def departure_for(anchor: Anchor) -> Location:
    if isinstance(anchor, FixedCommitment):
        return anchor.departure
    assert anchor.venue is not None
    return anchor.venue


def arrival_after(anchor: Anchor) -> Location:
    return anchor.arrival if isinstance(anchor, FixedCommitment) else departure_for(anchor)


@dataclass(frozen=True)
class Node:
    anchor: Anchor
    mandatory: bool
    cell: Cell
    tier: int


@dataclass(frozen=True)
class Graph:
    nodes: tuple[Node, ...]
    eligible_count: int
    limited: bool
    blockers: tuple[Reason, ...]
    exclusions: tuple[Reason, ...]
    rejected: tuple[Rejected, ...]

    def successors(self, previous: int):
        for index in range(previous + 1, len(self.nodes)):
            yield index, self.nodes[index]
            if self.nodes[index].mandatory:
                break


def normalize_inputs(inputs: SnapshotInputs) -> SnapshotInputs:
    candidates = {candidate.ref: candidate for candidate in inputs.candidates}
    if len(candidates) != len(inputs.candidates):
        raise ValueError("duplicate ref in the frozen catalog")
    versions = inputs.versions
    if (versions.objective_policy_version, versions.tie_policy_version, versions.search_policy_version) != (
        OBJECTIVE_POLICY, TIE_POLICY, SEARCH_POLICY,
    ):
        raise InputsExpired("this worker cannot serve the pinned objective or expansion policy")
    return inputs.model_copy(update={
        "candidates": tuple(sorted(candidates.values(), key=lambda candidate: candidate.ref.key)),
        "exclusions": sorted_reasons(inputs.exclusions),
    })


def prepare(request: SearchRequest, inputs: SnapshotInputs, feasibility: Feasibility) -> Graph:
    plan = request.plan
    required = set(plan.required_refs + plan.locked_refs)
    excluded = set(plan.excluded_refs)
    all_candidates = {candidate.ref: candidate for candidate in inputs.candidates}
    eligible: dict[Ref, Candidate] = {}
    exclusions = list(inputs.exclusions)
    blockers = []
    rejected = []
    for ref in sorted(set(all_candidates) | set(request.explicit_refs), key=lambda item: item.key):
        candidate = all_candidates.get(ref)
        evaluation = feasibility.evaluate(ref, candidate, plan, inputs)
        if evaluation.status != "eligible":
            reasons = evaluation.reasons or (
                Reason(code="MISSING_ASSIGNMENT" if candidate is None else "INELIGIBLE_ASSIGNMENT",
                       message="The assignment is unavailable for this search.", refs=(ref,)),
            )
            reasons = tuple(reason if ref in reason.refs else reason.model_copy(update={"refs": (*reason.refs, ref)})
                            for reason in reasons)
            exclusions.extend(reasons)
            rejected.append(Rejected(ref=ref, status=evaluation.status, reasons=sorted_reasons(reasons)))
            if ref in required:
                blockers.extend(reasons)
        elif candidate is None or candidate.start_utc is None or candidate.venue is None:
            raise ValueError("eligible candidates require resolved start and location in the frozen inputs")
        elif ref not in excluded:
            eligible[ref] = candidate
        if ref in excluded:
            reason = Reason(code="EXCLUDED_SELECTION", message="Excluded by the plan.", refs=(ref,))
            exclusions.append(reason)
            if evaluation.status == "eligible":
                rejected.append(Rejected(ref=ref, status="ineligible", reasons=(reason,)))

    if blockers:
        return Graph((), len(eligible), False, sorted_reasons(blockers), sorted_reasons(exclusions), tuple(rejected))

    locked = tuple(sorted(plan.locked_refs, key=lambda ref: _anchor_key(eligible[ref])))
    if locked != plan.locked_refs:
        blockers.append(Reason(code="LOCKED_STOP_ORDER_CONFLICT", message="Locked assignments must stay in order.",
                               refs=plan.locked_refs))
    anchors = sorted([*(eligible[ref] for ref in required), *plan.fixed], key=_anchor_key)
    if plan.final_ref and anchors[-1] != eligible[plan.final_ref]:
        blockers.append(Reason(code="FINAL_BEFORE_REQUIRED_COMMITMENT",
                               message="A required assignment or fixed commitment is after the final assignment.",
                               refs=tuple(sorted(required, key=lambda ref: ref.key)),
                               fixed_ids=tuple(item.id for item in plan.fixed)))
    if blockers:
        return Graph((), len(eligible), False, sorted_reasons(blockers), sorted_reasons(exclusions), tuple(rejected))

    skeleton = (plan.origin.point, *(point for anchor in anchors
                                    for point in (departure_for(anchor).point, arrival_after(anchor).point)))
    mandatory_nodes = [Node(anchor, True, cell(departure_for(anchor).point), 0) for anchor in anchors]
    optional_nodes = []
    for ref, candidate in eligible.items():
        if ref in required:
            continue
        if plan.final_ref and _anchor_key(candidate) >= _anchor_key(eligible[plan.final_ref]):
            exclusions.append(Reason(code="AFTER_FINAL_ASSIGNMENT", message="The assignment is after the final stop.",
                                     refs=(ref, plan.final_ref)))
            continue
        point = departure_for(candidate).point
        optional_nodes.append(Node(candidate, False, cell(point), corridor_tier(point, skeleton)))

    buckets = defaultdict(deque)
    preferred = set(plan.preferred_refs)
    for node in sorted(optional_nodes, key=lambda item: (
        item.tier, item.anchor.ref not in preferred, _anchor_key(item.anchor),
    )):
        buckets[node.cell].append(node)
    cells = deque(sorted(buckets, key=lambda key: (buckets[key][0].tier, key)))
    admitted = []
    while cells and len(admitted) < request.limits.max_optional_candidates:
        key = cells.popleft()
        admitted.append(buckets[key].popleft())
        if buckets[key]:
            cells.append(key)
    dropped = set(optional_nodes) - set(admitted)
    for node in dropped:
        exclusions.append(Reason(code="CANDIDATE_LIMIT", message="The candidate was outside this run's expansion limit.",
                                 refs=(node.anchor.ref,)))
    nodes = tuple(sorted([*mandatory_nodes, *admitted], key=lambda node: _anchor_key(node.anchor)))
    return Graph(nodes, len(eligible), bool(dropped), (), sorted_reasons(exclusions), tuple(rejected))


def freeze_roads(request: SearchRequest, inputs: SnapshotInputs, graph: Graph, source: RoadSource) -> Manifest:
    pairs = {}
    locations = (request.plan.origin, *(arrival_after(node.anchor) for node in graph.nodes))
    for previous, location in enumerate(locations, start=-1):
        for _, node in graph.successors(previous):
            destination = departure_for(node.anchor)
            key = (location.key, destination.key)
            pairs[key] = (location, destination)

    network = inputs.versions.network_version
    response = source.freeze(tuple(pairs[key] for key in sorted(pairs)), network) if pairs else ()
    roads = {}
    for road in response:
        key = road.from_key, road.to_key
        if key not in pairs or key in roads:
            raise ValueError("road source returned an unrequested or duplicate directed pair")
        if road.network_version != network:
            raise InputsExpired("the pinned road network is unavailable")
        roads[key] = road
    for from_key, to_key in pairs.keys() - roads.keys():
        roads[from_key, to_key] = Road(from_key=from_key, to_key=to_key, network_version=network,
                                      status="unavailable")
    return Manifest(request=request, inputs=inputs, roads=tuple(roads[key] for key in sorted(roads)),
                    rejected=graph.rejected)
