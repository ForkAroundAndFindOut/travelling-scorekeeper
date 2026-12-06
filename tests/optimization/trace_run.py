"""Measure the same synthetic inputs with fresh and reused directed-road fixture caches."""

import argparse
import json
import math
import os
from pathlib import Path
import platform
from statistics import median
from time import perf_counter

from backend.optimization.models import BASELINE, Manifest
from backend.optimization.search import solve
from backend.optimization.snapshot import canonical_bytes, freeze_roads, prepare

from synthetic import SyntheticFeasibility, SyntheticPricing, SyntheticRoads, vector


def _distribution(values):
    ordered = sorted(values)
    return {"p50": round(median(ordered), 3), "p95": round(ordered[math.ceil(0.95 * len(ordered)) - 1], 3)}


def measure(count):
    request, inputs = vector()
    authorities = SyntheticFeasibility()
    graph = prepare(request, inputs, authorities)
    hot = SyntheticRoads()
    freeze_roads(request, inputs, graph, hot)
    expected = None
    summary = {}
    for mode in ("cold", "warm"):
        freeze_ms, worker_ms = [], []
        reads = 0
        for _ in range(count):
            source = SyntheticRoads() if mode == "cold" else hot
            previous_reads = len(source.attempts)
            start = perf_counter()
            manifest = freeze_roads(request, inputs, graph, source)
            payload = canonical_bytes(manifest)
            freeze_ms.append(1000 * (perf_counter() - start))
            reads += len(source.attempts) - previous_reads
            start = perf_counter()
            run = solve(Manifest.model_validate_json(payload), SyntheticFeasibility(), SyntheticPricing(),
                        enforce_wall_limit=False)
            observed = canonical_bytes(run)
            worker_ms.append(1000 * (perf_counter() - start))
            if expected is None:
                expected = observed
            assert expected == observed
        summary[mode] = {"freezeMilliseconds": _distribution(freeze_ms), "workerMilliseconds": _distribution(worker_ms),
                         "uncachedDirectedFixtureReads": reads, "runs": count}
    leaders = {group.preset: group.result_ids[0] for group in run.groups}
    return {
        "provenance": "synthetic in-process authority fixtures, zero network calls",
        "baseline": BASELINE, "sharedContract": "ecc49ecc9047ffe8afb1133ef4e6ec9570132613",
        "host": {"os": platform.system(), "architecture": platform.machine(), "logicalCpus": os.cpu_count(),
                 "python": platform.python_version(), "processor": platform.processor()},
        "versions": run.versions.model_dump(by_alias=True), "snapshotId": run.snapshot_id,
        "bounds": run.search_limits.model_dump(by_alias=True), "frozenCandidates": len(inputs.candidates),
        "admittedCandidates": run.admitted_candidates, "directedEdges": len(manifest.roads),
        "expansions": run.expansions, "feasibleRoutes": run.feasible_routes_found,
        "returnedDistinctRoutes": len(run.results),
        "leaders": {preset: [ref.event_id for ref in next(route for route in run.results if route.id == id_).ordered_refs]
                    for preset, id_ in leaders.items()},
        "replay": "Every warm and cold JSON-reloaded result was byte-identical.",
        "phases": summary,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=30)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    result = json.dumps(measure(args.runs), indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(result, encoding="utf-8")
    print(result)
