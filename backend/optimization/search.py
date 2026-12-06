"""Bounded chronological multi-label search over one immutable manifest."""

import hashlib
from collections import defaultdict, deque
from dataclasses import dataclass
from time import monotonic
from typing import Any, Callable

from .geography import cell, collapse_neighbors, traversed
from .models import Candidate, Cell, Comparison, FixedCommitment, Manifest, OverlayLeg, Reason, Road, Route
from .ports import Feasibility, Pricing
from .ranking import rank
from .snapshot import (
    arrival_after, canonical_bytes, departure_for, fingerprint, normalize_inputs, prepare, sorted_reasons,
)


@dataclass(frozen=True)
class Label:
    state: Any
    path: tuple[int, ...] = ()
    bucket: Cell | None = None


class Frontier:
    """Round-robin geographic queues with local corridor widening."""

    def __init__(self):
        self.active = deque()
        self.queues = {}

    def push(self, bucket: Cell | None, tier: int, label: Label, indices: tuple[int | None, ...]):
        if bucket not in self.queues:
            self.queues[bucket] = (deque(), deque(), deque())
            self.active.append(bucket)
        self.queues[bucket][tier].append((label, indices, 0))

    def __iter__(self):
        while self.active:
            bucket = self.active.popleft()
            queues = self.queues[bucket]
            queue = next(queue for queue in queues if queue)
            label, indices, position = queue.popleft()
            if position + 1 < len(indices):
                queue.append((label, indices, position + 1))
            if any(queues):
                self.active.append(bucket)
            else:
                del self.queues[bucket]
            yield label, indices[position]


def _outgoing(graph, partition_buckets: bool):
    outgoing = {}
    for previous in range(-1, len(graph.nodes)):
        groups = defaultdict(list)
        for index, node in graph.successors(previous):
            bucket = node.cell if partition_buckets and not node.mandatory else None
            groups[node.tier, bucket].append(index)
        outgoing[previous] = tuple((tier, bucket, tuple(indices)) for (tier, bucket), indices in
                                   sorted(groups.items(), key=lambda item: (item[0][0], item[1][0])))
    return outgoing


def _annotate(reasons, anchors, from_location=None, to_location=None):
    refs = tuple(anchor.ref for anchor in anchors if isinstance(anchor, Candidate))
    fixed_ids = tuple(anchor.id for anchor in anchors if isinstance(anchor, FixedCommitment))
    for reason in reasons:
        yield reason.model_copy(update={
            "refs": reason.refs or refs,
            "fixed_ids": reason.fixed_ids or fixed_ids,
            "from_location": reason.from_location or from_location,
            "to_location": reason.to_location or to_location,
        })


def _overlay(origin, anchors, network, roads):
    legs = []
    corridor = [cell(origin.point)]
    geometry_complete = True
    location = origin
    for anchor in anchors:
        destination = departure_for(anchor)
        road = roads.get((location.key, destination.key))
        legs.append(OverlayLeg(from_location=location, to_location=destination, network_version=network))
        if road and road.geometry:
            corridor.extend(traversed(road.geometry))
        elif location.key != destination.key or road is None or road.duration_seconds != 0:
            geometry_complete = False
        corridor.append(cell(destination.point))
        location = arrival_after(anchor)
        if isinstance(anchor, FixedCommitment):
            legs.append(OverlayLeg(from_location=destination, to_location=location, fixed_id=anchor.id,
                                   network_version=network))
            corridor.append(cell(location.point))
    return tuple(legs), collapse_neighbors(corridor) if geometry_complete else None


def solve(manifest: Manifest, feasibility: Feasibility, pricing: Pricing, *,
          clock: Callable[[], float] = monotonic, enforce_wall_limit: bool = True) -> Comparison:
    """Replay with enforce_wall_limit=False to use only deterministic expansion limits."""
    deadline = clock() + manifest.request.limits.wall_seconds
    request = manifest.request
    plan = request.plan
    limits = request.limits
    inputs = normalize_inputs(manifest.inputs)
    graph = prepare(request, inputs, feasibility)
    snapshot_id = fingerprint(manifest)
    network = inputs.versions.network_version
    roads = {(road.from_key, road.to_key): road for road in manifest.roads}
    if len(roads) != len(manifest.roads) or any(road.network_version != network for road in roads.values()):
        raise ValueError("the manifest contains duplicate or mismatched road estimates")
    reasons = set(graph.exclusions + graph.blockers)
    exclusions = defaultdict(list)
    for reason in graph.exclusions:
        for ref in reason.refs:
            exclusions[ref].append(reason)
    partial = graph.limited
    if partial:
        reasons.add(Reason(code="CANDIDATE_LIMIT", message="Some candidates were deferred by the candidate limit."))
    routes = []
    attempted_terminals = set()
    expansions = 0
    frontier = Frontier()
    last_mandatory = max((index for index, node in enumerate(graph.nodes) if node.mandatory), default=-1)
    preferred = set(plan.preferred_refs)
    by_bucket = _outgoing(graph, True)
    by_tier = _outgoing(graph, False)

    def schedule(label: Label):
        previous = label.path[-1] if label.path else -1
        if previous >= last_mandatory and any(isinstance(graph.nodes[index].anchor, Candidate)
                                             for index in label.path):
            frontier.push(label.bucket, 0, label, (None,))
        for tier, bucket, indices in (by_bucket if label.bucket is None else by_tier)[previous]:
            frontier.push(label.bucket if label.bucket is not None else bucket, tier, label, indices)

    if graph.nodes and not graph.blockers:
        schedule(Label(feasibility.initial(manifest)))
    for label, index in frontier:
        if index is None and label.path in attempted_terminals:
            continue
        if expansions >= limits.max_expansions:
            partial = True
            reasons.add(Reason(code="EXPANSION_LIMIT", message="The deterministic expansion limit was reached."))
            break
        if enforce_wall_limit and clock() >= deadline:
            partial = True
            reasons.add(Reason(code="SEARCH_DEADLINE", message="The wall-clock search limit was reached."))
            break
        expansions += 1
        if index is not None:
            node = graph.nodes[index]
            previous = graph.nodes[label.path[-1]].anchor if label.path else None
            location = arrival_after(previous) if previous is not None else plan.origin
            destination = departure_for(node.anchor)
            road = roads.get((location.key, destination.key))
            if road is None:
                road = Road(from_key=location.key, to_key=destination.key,
                            network_version=network, status="unavailable")
            transition = feasibility.advance(label.state, node.anchor, road, manifest)
            related = (node.anchor,) if previous is None else (previous, node.anchor)
            reasons.update(_annotate(transition.reasons, related, location, destination))
            partial |= transition.indeterminate or road.status == "unavailable"
            if road.status != "ok":
                reasons.update(_annotate((Reason(code=f"ROAD_{road.status.upper()}",
                                                  message=f"Directed road estimate: {road.status.replace('_', ' ')}."),),
                                         related, location, destination))
            for state in transition.successors:
                bucket = node.cell if label.bucket is None and not node.mandatory else label.bucket
                schedule(Label(state, (*label.path, index), bucket))
            continue

        attempted_terminals.add(label.path)
        anchors = tuple(graph.nodes[node_index].anchor for node_index in label.path)
        validation = feasibility.validate(anchors, manifest)
        reasons.update(_annotate(validation.reasons, anchors))
        partial |= validation.status == "indeterminate"
        if validation.status != "feasible":
            continue
        ledger = pricing.price(validation, anchors, manifest)
        assignments = tuple(anchor for anchor in anchors if isinstance(anchor, Candidate))
        refs = tuple(assignment.ref for assignment in assignments)
        route_id = hashlib.sha256(snapshot_id.encode("ascii") + b"\n" +
                                  b"\n".join(canonical_bytes(ref) for ref in refs)).hexdigest()
        omitted = []
        for ref in sorted(preferred - set(refs), key=lambda item: item.key):
            omitted.extend(exclusions.get(ref) or (Reason(code="PREFERENCE_NOT_SELECTED",
                                                          message="This eligible preference is outside the chosen sequence.",
                                                          refs=(ref,)),))
        legs, corridor = _overlay(plan.origin, anchors, network, roads)
        terminal = anchors[-1]
        terminal_cell = cell(arrival_after(terminal).point)
        routes.append(Route(
            id=route_id, ordered_refs=refs,
            venue_ids=tuple(item.physical_site_id or departure_for(item).id for item in assignments),
            legs=legs, terminal_region=terminal.terminal_region if isinstance(terminal, Candidate) else None,
            terminal_cell=terminal_cell, route_bucket=label.bucket if label.bucket is not None else terminal_cell,
            corridor_cells=corridor, preferred_stop_count=len(set(refs) & preferred),
            omitted_preferences=sorted_reasons(omitted), validation=validation, ledger=ledger,
        ))

    groups, selected, incomplete, incomplete_count, ranking_interrupted = rank(
        tuple(routes), request.objective, limits.max_results_per_preset,
        stop=lambda: enforce_wall_limit and clock() >= deadline,
    )
    if ranking_interrupted:
        partial = True
        reasons.add(Reason(code="RANKING_DEADLINE", message="The deadline limited preset comparisons."))
    if not partial and preferred:
        feasible_orders = defaultdict(list)
        for route in routes:
            refs = set(route.ordered_refs)
            for ref in refs & preferred:
                feasible_orders[ref].append(refs)
        selected = tuple(_explain_omissions(route, feasible_orders) for route in selected)
    status = "partial" if partial else ("complete" if routes else "no_feasible_route")
    if not routes and not reasons:
        reasons.add(Reason(code="NO_ELIGIBLE_ROUTE", message="No nonempty route meets the frozen plan."))
    return Comparison(
        snapshot_id=snapshot_id, versions=inputs.versions, as_of=inputs.as_of, draft=plan.draft, status=status,
        groups=groups, results=selected, incomplete_result_ids=incomplete, reasons=sorted_reasons(reasons),
        search_limits=limits, expansions=expansions, eligible_candidates=graph.eligible_count,
        admitted_candidates=sum(isinstance(node.anchor, Candidate) for node in graph.nodes),
        feasible_routes_found=len(routes), incomplete_routes_found=incomplete_count,
    )


def _explain_omissions(route: Route, feasible_orders) -> Route:
    chosen = set(route.ordered_refs)
    reasons = []
    for reason in route.omitted_preferences:
        if reason.code == "PREFERENCE_NOT_SELECTED" and not any(
            chosen <= option for option in feasible_orders[reason.refs[0]]
        ):
            reason = reason.model_copy(update={
                "code": "PREFERENCE_CONFLICTS_WITH_SEQUENCE",
                "message": "This preference cannot be added while keeping these assignments and fixed travel.",
            })
        reasons.append(reason)
    return route.model_copy(update={"omitted_preferences": sorted_reasons(reasons)})
