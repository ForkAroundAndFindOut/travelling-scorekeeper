"""Versioned preset ordering, dominance, and geographic diversification."""

from .geography import collapse_neighbors
from .models import PRESETS, Objective, Preset, ResultGroup, Route


def balanced_score_numerator(route: Route) -> int:
    """Return utility in cents times 3600 for exact prorating of unpaid seconds."""
    assert route.ledger.net_cents is not None
    cents = route.ledger.net_cents - 2_500 * route.low_slack_count + 1_000 * route.preferred_stop_count
    return 3_600 * cents - 2_500 * route.ledger.unpaid_driving_seconds


def _rank_key(route: Route, preset: Preset):
    assert route.ledger.net_cents is not None
    drive = route.validation.travel_seconds
    net = route.ledger.net_cents
    preferred = route.preferred_stop_count
    refs = tuple(ref.key for ref in route.ordered_refs)
    if preset == "max_earnings":
        return (-net, -preferred, drive, refs)
    if preset == "min_driving":
        return (drive, -net, -preferred, refs)
    return (-balanced_score_numerator(route), refs)


def _dominance_metrics(route: Route):
    slack = route.minimum_slack
    return (
        route.ledger.net_cents,
        -route.validation.travel_seconds,
        -route.ledger.unpaid_driving_seconds,
        route.preferred_stop_count,
        -route.low_slack_count,
        slack if slack is not None else float("inf"),
    )


def _dominates(left, right) -> bool:
    return left != right and all(a >= b for a, b in zip(left, right, strict=True))


def distinct(left: Route, right: Route) -> bool:
    if collapse_neighbors(left.venue_ids) == collapse_neighbors(right.venue_ids):
        return False
    if left.terminal_cell != right.terminal_cell:
        return True
    if left.corridor_cells is None or right.corridor_cells is None:
        return False
    a, b = set(left.corridor_cells), set(right.corridor_cells)
    return bool(a | b) and 4 * len(a & b) <= 3 * len(a | b)


def _diverse(ranked: list[Route], limit: int) -> tuple[Route, ...]:
    selected: list[Route] = []
    deferred = []
    buckets = set()
    for route in ranked:
        if route.route_bucket in buckets:
            deferred.append(route)
        elif all(distinct(route, other) for other in selected):
            selected.append(route)
            buckets.add(route.route_bucket)
            if len(selected) == limit:
                return tuple(selected)
    for route in deferred:
        if all(distinct(route, other) for other in selected):
            selected.append(route)
            if len(selected) == limit:
                break
    return tuple(selected)


def rank(routes: tuple[Route, ...], objective: Objective, limit: int, *, stop=lambda: False):
    comparable = [route for route in routes if route.ledger.status != "incomplete"]
    incomplete = tuple(sorted((route for route in routes if route.ledger.status == "incomplete"),
                              key=lambda route: (tuple(ref.key for ref in route.ordered_refs), route.id)))
    groups = []
    selected = {}
    ranked_frontiers = {}
    interrupted = False
    for preset in PRESETS if objective == "compare" else (objective,):
        floor = 1
        if preset == "min_driving":
            largest = max((len(route.ordered_refs) for route in routes), default=0)
            floor = min(3, largest) if largest else 3
        eligible = [(route, _dominance_metrics(route))
                    for route in comparable if len(route.ordered_refs) >= floor]
        # Dominance is only comparable within the current preset's opportunity floor.
        if floor not in ranked_frontiers:
            frontier = set()
            for index, metrics in enumerate(sorted({metrics for _, metrics in eligible}, reverse=True)):
                # Reserve a small finishing pass so a search deadline leaves useful certified options.
                if index >= 16 and stop():
                    interrupted = True
                    break
                # A later, lexicographically smaller vector cannot dominate one already checked.
                if not any(_dominates(other, metrics) for other in frontier):
                    frontier.add(metrics)
            ranked_frontiers[floor] = frontier
        frontier = ranked_frontiers[floor]
        ordered = sorted((route for route, metrics in eligible if metrics in frontier),
                         key=lambda route: _rank_key(route, preset))
        options = _diverse(ordered, limit)
        selected.update((route.id, route) for route in options)
        groups.append(ResultGroup(preset=preset, result_ids=tuple(route.id for route in options),
                                  opportunity_floor=floor, relaxed_floor=preset == "min_driving" and floor < 3))
    selected.update((route.id, route) for route in incomplete[:limit])
    return tuple(groups), tuple(selected.values()), tuple(route.id for route in incomplete[:limit]), len(incomplete), interrupted
