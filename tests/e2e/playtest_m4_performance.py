"""Measure warm requests against the joined private evaluation instance."""

import argparse
import json
from math import ceil
import os
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4

import httpx

from backend.venues.resolver import stable_id
from tests.e2e.playtest_m4 import body, poll, rpc


def timings(samples):
    values = sorted(samples)
    return {"samples": len(values), "p50Ms": round(median(values), 2),
            "p95Ms": round(values[ceil(0.95 * len(values)) - 1], 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True)
    parser.add_argument("--scenario", type=Path, required=True)
    parser.add_argument("--proof", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    scenario = json.loads(args.scenario.read_bytes())
    proof = json.loads(args.proof.read_bytes())
    token = os.environ.get("SCOREKEEPER_TEST_TOKEN")
    if not token:
        parser.error("Set SCOREKEEPER_TEST_TOKEN for the evaluation app")
    plan = scenario["plan"]
    plan["selections"] = {key: proof["checks"]["P7"][key]
                          for key in ("required", "preferred", "excluded", "finalRef")}
    stop = next(item for item in scenario["stops"] if item["role"] == "required")
    ref = stable_id("event", stop["provider"], str(stop["sourceEventId"]))
    result = {"networkVersion": scenario["networkVersion"], "cacheCondition": "warm, after one priming request per workload"}
    with httpx.Client(base_url=args.api, headers={"Authorization": f"Bearer {token}"}, timeout=30) as client:
        venue = body(client.get(f"/events/{ref}"))["venue"]
        origin = plan["origin"]
        endpoint = {"id": venue["id"], "point": venue["entrance"] or venue["point"],
                    "coordinateVersion": venue["coordinateVersion"]}
        road_request = {"pairs": [{"origin": origin, "destination": endpoint}, {"origin": endpoint, "destination": origin}],
                        "networkVersion": scenario["networkVersion"]}
        road = []
        for sample in range(31):
            before = perf_counter()
            values = rpc(client, "/routes/estimate", road_request)["estimates"]
            if sample:
                road.append((perf_counter() - before) * 1000)
            assert all(item["status"] == "ok" for item in values)
        result["directedRoadLookup"] = timings(road)

        draft = proof["checks"]["P9"]
        path = f"/itineraries/{draft['draftId']}"
        manual = []
        for sample in range(11):
            before = perf_counter()
            accepted = rpc(client, path + "/validate", {"expectedDraftVersion": draft["editedRevision"]})
            current = poll(client, path, lambda value: value["assessmentGeneration"] >= accepted["generation"]
                           and value["assessment"]["status"] == "complete")
            if sample:
                manual.append((perf_counter() - before) * 1000)
            assert current["assessment"]["validation"]["status"] == "feasible"
        result["manualValidation"] = timings(manual)

        submission, completion = [], []
        for sample in range(6):
            before = perf_counter()
            job = rpc(client, "/optimization/jobs", {"input": plan, "objective": "compare",
                      "requestedCount": 3, "idempotencyKey": str(uuid4())})
            queued = (perf_counter() - before) * 1000
            job = poll(client, f"/optimization/jobs/{job['id']}", lambda value: value["status"] in {"completed", "failed"})
            if sample:
                submission.append(queued)
                completion.append((perf_counter() - before) * 1000)
            assert job["status"] == "completed" and len(job["results"]) >= 3
        result["regionalSearch"] = {"submit": timings(submission), "complete": timings(completion),
                                    "eligibleCandidates": job["search"]["eligibleCandidates"],
                                    "expansions": job["search"]["expansions"]}
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
