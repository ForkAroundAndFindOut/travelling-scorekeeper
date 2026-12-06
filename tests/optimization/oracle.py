"""Independent small-instance oracle. Uses no W8 admission, graph, transition or ranking code."""

from itertools import combinations

from backend.optimization.models import Manifest


def enumerate_feasible(request, inputs, road_source, validator, pricing):
    plan = request.plan
    required = set(plan.required_refs + plan.locked_refs)
    excluded = set(plan.excluded_refs)
    candidates = [candidate for candidate in inputs.candidates
                  if validator.evaluate(candidate.ref, candidate, plan, inputs).status == "eligible"
                  and candidate.ref not in excluded]
    if len(candidates) > 14:
        raise ValueError("exhaustive fixture limit exceeded")
    locations = {location.key: location for location in (
        plan.origin, *(candidate.venue for candidate in candidates),
        *(location for fixed in plan.fixed for location in (fixed.departure, fixed.arrival)),
    )}
    all_pairs = tuple((a, b) for a in locations.values() for b in locations.values())
    manifest = Manifest(request=request, inputs=inputs, roads=road_source.freeze(all_pairs, inputs.versions.network_version))
    feasible = {}
    for count in range(1, len(candidates) + 1):
        for combination in combinations(candidates, count):
            anchors = tuple(sorted((*combination, *plan.fixed),
                                   key=lambda anchor: (anchor.start_utc, getattr(anchor, "id", ""))))
            refs = tuple(anchor.ref for anchor in anchors if hasattr(anchor, "ref"))
            if not required.issubset(refs):
                continue
            if tuple(ref for ref in refs if ref in plan.locked_refs) != plan.locked_refs:
                continue
            if plan.final_ref and getattr(anchors[-1], "ref", None) != plan.final_ref:
                continue
            validation = validator.validate(anchors, manifest)
            if validation.status == "feasible":
                feasible[refs] = (validation, pricing.price(validation, anchors, manifest))
    return feasible
