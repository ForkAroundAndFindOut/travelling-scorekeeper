from dataclasses import replace

import pytest

from backend.optimization.geography import cell, corridor_tier, traversed
from backend.optimization.models import Document, FixedCommitment, Manifest, Ref
from backend.optimization.ports import Transition
from backend.optimization.ranking import balanced_score_numerator, distinct
from backend.optimization.search import solve
from backend.optimization.snapshot import canonical_bytes, prepare

from tests.optimization.oracle import enumerate_feasible
from tests.optimization.synthetic import (
    A, E1, E2, END, EXCLUDED, HOME, POSTPONED, T1, T2, W1, W2, SyntheticFeasibility,
    SyntheticPricing, SyntheticRoads, at, event, frozen, place, vector,
)


def independent_comparison_oracle():
    request, inputs = vector()
    return enumerate_feasible(request, inputs, SyntheticRoads(), SyntheticFeasibility(), SyntheticPricing())


def model_result(request, inputs, roads=None):
    return solve(frozen(request, inputs, roads), SyntheticFeasibility(), SyntheticPricing())


def routes_for(result, preset):
    group = next(group for group in result.groups if group.preset == preset)
    lookup = {route.id: route for route in result.results}
    return tuple(lookup[id_] for id_ in group.result_ids)


def test_exhaustive_oracle():
    exact = independent_comparison_oracle()
    request, inputs = vector()
    rules, pricing = SyntheticFeasibility(), SyntheticPricing()
    result = solve(frozen(request, inputs), rules, pricing)
    assert result.status == "complete"
    assert result.feasible_routes_found == len(exact) == len(pricing.priced) == 10
    assert len(result.results) == 3
    for route in result.results:
        validation, ledger = exact[route.ordered_refs]
        assert (route.validation, route.ledger) == (validation, ledger)
        assert route.ordered_refs in rules.validated
        assert route.ordered_refs[0] == A.ref
        assert EXCLUDED.ref not in route.ordered_refs

    expected = {
        "balanced": ((A.ref, E1.ref, E2.ref), 70_000),
        "max_earnings": ((A.ref, W1.ref, W2.ref), 71_800),
        "min_driving": ((A.ref, T1.ref, T2.ref), 67_500),
    }
    assert {preset: (routes_for(result, preset)[0].ordered_refs, routes_for(result, preset)[0].ledger.net_cents)
            for preset in expected} == expected
    east, west = (routes_for(result, preset)[0] for preset in ("balanced", "max_earnings"))
    assert balanced_score_numerator(east) == 71_000 * 3_600
    assert balanced_score_numerator(west) == 69_300 * 3_600
    fractional = east.model_copy(update={"ledger": east.ledger.model_copy(update={"unpaid_driving_seconds": 1})})
    assert balanced_score_numerator(fractional) == 71_000 * 3_600 - 2500
    assert any(reason.refs == (E2.ref,) for reason in west.omitted_preferences)
    assert all(len(group.result_ids) == 3 for group in result.groups)


def test_profitable_indirect_corridor_and_shared_fixed_final():
    request, inputs = vector(candidates=(A, E1, E2, T1, T2, W1, W2, END), required=(A.ref, END.ref), final=END.ref)
    result = model_result(request, inputs)
    exact = enumerate_feasible(request, inputs, SyntheticRoads(), SyntheticFeasibility(), SyntheticPricing())
    assert result.feasible_routes_found == len(exact)
    assert max(ledger.net_cents for refs, (_, ledger) in exact.items() if W1.ref in refs) > max(
        ledger.net_cents for refs, (_, ledger) in exact.items() if W1.ref not in refs
    )
    assert all(route.ordered_refs[-1] == END.ref for route in result.results)
    lead = routes_for(result, "max_earnings")[0]
    assert lead.ordered_refs == (A.ref, W1.ref, W2.ref, END.ref)
    assert corridor_tier(W1.venue.point, (A.venue.point, END.venue.point)) >= 1
    east = next(route for route in result.results if E1.ref in route.ordered_refs)
    assert east.terminal_cell == lead.terminal_cell and distinct(east, lead)
    alias = east.model_copy(update={"ordered_refs": (*east.ordered_refs[:-1], Ref(event_id="other-game"))})
    assert not distinct(east, alias)
    assert not distinct(east.model_copy(update={"corridor_cells": None}), lead)


def test_incomplete_expense_is_immutable_and_enters_new_comparable_group():
    request, inputs = vector()
    missing_inputs = inputs.model_copy(update={"expenses": Document.from_value({})})
    old = frozen(request, missing_inputs)
    old_result = solve(old, SyntheticFeasibility(), SyntheticPricing())
    assert old_result.incomplete_routes_found == 2
    assert len(old_result.incomplete_result_ids) == 2
    missing = [route for route in old_result.results if route.id in old_result.incomplete_result_ids]
    for route in missing:
        assert route.ledger.net_cents is None
        assert route.ledger.missing_lines[0].assignment_ref == E2.ref
        assert route.ledger.missing_lines[0].id == "east-parking"
        assert dict(route.ledger.known_subtotals)["grossCents"] > 0
    assert all(route.id not in old_result.incomplete_result_ids
               for route in routes_for(old_result, "balanced"))

    updated = model_result(request, inputs.model_copy(update={
        "versions": inputs.versions.model_copy(update={"expense_version": "synthetic-expenses-2"}),
    }))
    assert updated.incomplete_routes_found == 0
    assert E2.ref in routes_for(updated, "balanced")[0].ordered_refs
    assert updated.snapshot_id != old_result.snapshot_id
    loaded = Manifest.model_validate_json(canonical_bytes(old))
    assert canonical_bytes(solve(loaded, SyntheticFeasibility(), SyntheticPricing(), enforce_wall_limit=False)) == canonical_bytes(old_result)


def test_no_route_and_fewer_routes_keep_explicit_reasons():
    request, inputs = vector(candidates=(A, W1, W2, POSTPONED), required=(A.ref, POSTPONED.ref))
    result = model_result(request, inputs)
    assert result.status == "no_feasible_route"
    editor_evaluation = SyntheticFeasibility().evaluate(POSTPONED.ref, POSTPONED, request.plan, inputs)
    assert editor_evaluation.reasons[0] in result.reasons

    request, inputs = vector(candidates=(A, E1, W1), required=(A.ref, E1.ref, W1.ref))
    conflict = model_result(request, inputs)
    assert conflict.status == "no_feasible_route"
    assert any(set(reason.refs) == {E1.ref, W1.ref} for reason in conflict.reasons)

    request, inputs = vector(candidates=(A, T1), required=(A.ref, T1.ref), preferred=(), excluded=())
    result = model_result(request, inputs)
    assert len(result.results) == 1
    min_group = next(group for group in result.groups if group.preset == "min_driving")
    assert min_group.relaxed_floor and min_group.opportunity_floor == 2
    assert {group.result_ids for group in result.groups} == {(result.results[0].id,)}


def test_optional_cut_and_deadline_are_partial():
    dense = tuple(event(f"dense-{i:02}", 14_400, T1.venue, 99_000) for i in range(15))
    request, inputs = vector(candidates=(A, *dense, W1, E1), preferred=(), excluded=(), max_optional_candidates=3)
    authority = SyntheticFeasibility()
    graph = prepare(request, inputs, authority)
    assert graph.limited
    assert {W1.ref, E1.ref}.issubset({node.anchor.ref for node in graph.nodes})
    result = model_result(request, inputs)
    assert result.status == "partial" and result.admitted_candidates == 4
    assert any(reason.code == "CANDIDATE_LIMIT" for reason in result.reasons)

    request, inputs = vector(max_expansions=1)
    result = model_result(request, inputs)
    assert result.status == "partial" and result.expansions == 1
    assert any(reason.code == "EXPANSION_LIMIT" for reason in result.reasons)
    clock = iter((0.0, 16.0)).__next__
    interrupted = solve(frozen(request, inputs), SyntheticFeasibility(), SyntheticPricing(), clock=clock)
    assert interrupted.status == "partial" and interrupted.expansions == 0
    assert any(reason.code == "SEARCH_DEADLINE" for reason in interrupted.reasons)

    request, inputs = vector(candidates=(A, W1), required=(A.ref, W1.ref))
    result = model_result(request, inputs, SyntheticRoads(unavailable={(A.venue.id, W1.venue.id)}))
    assert result.status == "partial" and not result.results
    assert any(reason.code == "ROAD_UNAVAILABLE" for reason in result.reasons)


def test_fixed_travel_moves_arrival_anchor_and_charges_once():
    transfer = FixedCommitment(id="synthetic-ferry", start_utc=at(10_000), departure=A.venue, arrival=E1.venue,
                               commitment=Document.from_value({"duration": 2_000, "fareCents": 1700}))
    request, inputs = vector(candidates=(A, E1, E2), required=(A.ref, E1.ref, E2.ref), preferred=(), fixed=(transfer,))
    manifest = frozen(request, inputs)
    result = solve(manifest, SyntheticFeasibility(), SyntheticPricing())
    route, = result.results
    assert route.ordered_refs == (A.ref, E1.ref, E2.ref)
    assert dict(route.ledger.known_subtotals)["knownExpenseCents"] == 2200
    assert [(leg.from_location.id, leg.to_location.id, leg.fixed_id) for leg in route.legs][1:4] == [
        (A.venue.id, A.venue.id, None), (A.venue.id, E1.venue.id, transfer.id), (E1.venue.id, E1.venue.id, None),
    ]

    missed = transfer.model_copy(update={"departure": W2.venue})
    request, inputs = vector(candidates=(A, E1, E2), required=(A.ref, E1.ref, E2.ref), preferred=(), fixed=(missed,))
    assert model_result(request, inputs).status == "no_feasible_route"


def test_retains_second_transition_state_and_requires_full_validation():
    class TwoStates(SyntheticFeasibility):
        def advance(self, state, anchor, road, manifest):
            attempt = super().advance(state, anchor, road, manifest)
            if anchor.ref == A.ref and attempt.successors:
                good, = attempt.successors
                return Transition(successors=(replace(good, available_seconds=40_000), good))
            return attempt

    request, inputs = vector(candidates=(A, W1), required=(A.ref, W1.ref))
    manifest = frozen(request, inputs)
    assert solve(manifest, TwoStates(), SyntheticPricing()).feasible_routes_found == 1

    class RejectTerminal(TwoStates):
        def validate(self, anchors, manifest):
            return super().validate(anchors, manifest).model_copy(update={"status": "infeasible"})

    pricing = SyntheticPricing()
    result = solve(manifest, RejectTerminal(), pricing)
    assert result.status == "no_feasible_route" and not pricing.priced


def test_direction_cell_geometry_and_hash_stability():
    p, q = place("p", 23, -96).point, place("q", 23, -93).point
    assert cell(p) == (0, 0)
    assert traversed((p, q)) == tuple((i, 0) for i in range(7))
    assert traversed((q, p)) == tuple((i, 0) for i in reversed(range(7)))
    source = SyntheticRoads()
    roads = source.freeze(((HOME, A.venue), (A.venue, HOME)), "test")
    assert [road.status for road in roads] == ["ok", "no_route"]
    request, inputs = vector()
    manifest = frozen(request, inputs)
    assert canonical_bytes(manifest) == canonical_bytes(Manifest.model_validate_json(canonical_bytes(manifest)))


def test_hard_driving_rule_applies_before_every_preset():
    request, inputs = vector(candidates=(A, W1, W2), required=(A.ref, W1.ref, W2.ref), preferred=(), excluded=())
    plan = request.plan.model_copy(update={"policy": Document.from_value({"maxDailyDriveHours": 2})})
    result = model_result(request.model_copy(update={"plan": plan}), inputs)
    assert result.status == "no_feasible_route"
    assert all(not group.result_ids for group in result.groups)
    assert any(reason.code == "MAX_DAILY_DRIVING" for reason in result.reasons)
