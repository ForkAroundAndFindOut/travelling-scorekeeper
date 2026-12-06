"""Execute the private, pinned real-data M4 API playtest against the running app."""

import argparse
from collections import Counter
import csv
from datetime import datetime
from hashlib import sha256
import io
from itertools import combinations
import json
import os
from pathlib import Path
from statistics import median
from time import perf_counter, sleep
from urllib.parse import quote
from uuid import uuid4

import httpx

from backend.venues.resolver import stable_id


def body(response):
    if response.is_error:
        raise RuntimeError(f"{response.request.method} {response.request.url.path} "
                           f"{response.status_code} {response.text[:700]}")
    return response.json()


def poll(client, path, finished, *, attempts=80):
    for _ in range(attempts):
        data = body(client.get(path))
        if finished(data):
            return data
        sleep(0.25)
    raise RuntimeError(f"Timed out waiting for {path}")


def rpc(client, path, payload):
    return body(client.post(path, json=payload))


def estimate(client, line, *, cents):
    kind, key, ref = line["kind"], line["expenseLineId"], line["ref"]
    path = "/finance/expenses/" + quote(key, safe="")
    current = client.get(path)
    version = 0 if current.status_code == 404 else body(current)["version"]
    return body(client.put(path, json={
        "expectedVersion": version, "basis": "forecast",
        "terms": {"kind": kind, "assignmentRef": ref, "amountCents": cents, "reimbursed": False},
    }))


def test_routes(client, plan, *, count=3):
    before = perf_counter()
    queued = rpc(client, "/optimization/jobs", {
        "input": plan, "objective": "compare", "requestedCount": count, "idempotencyKey": str(uuid4()),
    })
    job = poll(client, f"/optimization/jobs/{queued['id']}",
               lambda value: value["status"] in {"completed", "failed"})
    if job["status"] != "completed":
        raise RuntimeError(f"Comparison failed with {job.get('failureCode')}")
    return job, round((perf_counter() - before) * 1000, 1)


def distinct_routes(left, right, venues):
    def sequence(route):
        return tuple(venues[ref["eventId"]] for ref in route["orderedRefs"])

    if sequence(left) == sequence(right):
        return False
    if left["terminalRegion"] != right["terminalRegion"]:
        return True
    a, b = set(left["corridorCells"]), set(right["corridorCells"])
    return bool(a and b) and len(a & b) / len(a | b) <= 0.75


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True)
    parser.add_argument("--scenario", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--discovery-only", action="store_true", help="stop after the real catalog and selection checks")
    args = parser.parse_args()
    token = os.environ.get("SCOREKEEPER_TEST_TOKEN")
    if not token:
        parser.error("Set SCOREKEEPER_TEST_TOKEN for the evaluation app")
    scenario = json.loads(args.scenario.read_bytes())
    proof = {"planningClock": scenario["asOf"], "networkVersion": scenario["networkVersion"], "checks": {}}
    checks = proof["checks"]
    try:
        with httpx.Client(base_url=args.api, headers={"Authorization": f"Bearer {token}"}, timeout=25) as client:
            assert body(client.get("/session"))["mode"] == "private"
            event_rows = {}
            for stop in scenario["stops"]:
                identifier = stable_id("event", stop["provider"], str(stop["sourceEventId"]))
                row = body(client.get(f"/events/{identifier}"))
                assert datetime.fromisoformat(row["event"]["startUtc"].replace("Z", "+00:00")) == datetime.fromisoformat(
                    stop["startUtc"].replace("Z", "+00:00"),
                )
                assert row["venue"]["point"] and row["venue"]["coordinateVersion"]
                event_rows[stop["role"]] = row
            event_ids = {role: {"eventId": row["event"]["id"], "sessionId": None} for role, row in event_rows.items()}
            checks["P1"] = {"verifiedStopsBySport": Counter(row["event"]["sportId"] for row in event_rows.values())}
            checks["P2"] = {role: row["venue"]["id"] for role, row in event_rows.items()}
            plan = scenario["plan"]
            origin = plan["origin"]
            params = {"originLatitude": origin["point"]["latitude"], "originLongitude": origin["point"]["longitude"]}
            times = []
            for _ in range(15):
                start = perf_counter()
                page = body(client.get("/events", params={**params, "sportId": "basketball"}))
                times.append((perf_counter() - start) * 1000)
                assert page["totalEvents"] > 0 and page["mapVenues"]
            checks["P3"] = {"mapVenueCount": page["totalVenues"], "apiP50Ms": round(median(times), 1),
                            "apiP95Ms": round(sorted(times)[14], 1)}
            team = event_rows["required"]["event"]["teamIds"][0]
            criteria = {"sportId": "basketball", "leagueId": "ncaa-mbb", "teamId": team, **plan["availability"]}
            filtered = body(client.get("/events", params=criteria))
            assert filtered["totalEvents"] > 0
            checks["P4"] = {**criteria, "matching": filtered["totalEvents"]}
            named_origin = rpc(client, "/origins", {
                "name": "M4 Raleigh origin", "point": origin["point"],
                "timeZone": plan["originTimeZone"], "source": "manual",
            })
            checks["P5"] = {"originId": named_origin["id"]}
            assert any(row["id"] == named_origin["id"] for row in body(client.get("/origins")))
            venue = event_rows["required"]["venue"]
            pins = [rpc(client, "/pins", {"venueId": venue["id"], "eventId": ref})["id"]
                    for ref in (None, event_ids["required"]["eventId"])]
            assert len(set(pins)) == 2 and set(pins) <= {row["id"] for row in body(client.get("/pins"))}
            checks["P6"] = {"pinIds": pins}
            required, preferred, excluded = (event_ids[role] for role in ("required", "preferred", "excluded"))
            plan["selections"] = {"required": [required], "preferred": [preferred], "excluded": [excluded], "finalRef": None}
            checks["P7"] = dict(plan["selections"])
            if args.discovery_only:
                return
            endpoint = {"id": venue["id"], "point": venue["entrance"] or venue["point"],
                        "coordinateVersion": venue["coordinateVersion"]}
            pairs = [{"origin": origin, "destination": endpoint}, {"origin": endpoint, "destination": origin}]
            road_request = {"pairs": pairs, "networkVersion": scenario["networkVersion"]}
            times, variants = [], []
            for _ in range(16):
                start = perf_counter()
                variants.append(rpc(client, "/routes/estimate", road_request)["estimates"])
                times.append((perf_counter() - start) * 1000)
            assert variants[0] == variants[1]
            assert all(row["source"] == "osrm" and row["status"] == "ok" for row in variants[0])
            geometry = rpc(client, "/routes/geometry", road_request)["legs"]
            assert all(leg["status"] == "ok" and leg["geojson"] for leg in geometry)
            checks["P8"] = {
                "firstLookupMs": round(times[0], 2), "warmP50Ms": round(median(times[1:]), 2),
                "warmP95Ms": round(max(times[1:]), 2), "routeGeometry": "both directions verified",
                "travel": [{key: row[key] for key in ("durationSeconds", "distanceMeters", "networkVersion")}
                           for row in variants[0]],
            }
            if "outside" in event_rows:
                outside = event_rows["outside"]["venue"]
                external = {"id": outside["id"], "point": outside["point"], "coordinateVersion": outside["coordinateVersion"]}
                out = rpc(client, "/routes/estimate", {"networkVersion": scenario["networkVersion"],
                          "pairs": [{"origin": origin, "destination": external}]})
                assert out["estimates"][0]["status"] == "out_of_coverage"
                checks["P5"]["outsideRoadStatus"] = out["estimates"][0]["status"]
            profile = client.get("/finance/profiles/default")
            if profile.status_code == 404:
                body(client.put("/finance/profiles/default", json={
                    "expectedVersion": 0, "terms": {"work": {"hourlyUsd": "60"},
                    "travelHourlyUsd": "25", "mileageUsdPerMile": "0.55", "vehicleUsdPerMile": "0.30"},
                }))
            for role, ref in event_ids.items():
                if role != "outside":
                    key = "parking:" + json.dumps([ref["eventId"], None], separators=(",", ":"))
                    estimate(client, {"kind": "parking", "expenseLineId": key, "ref": ref}, cents=0)
            start = perf_counter()
            manual = rpc(client, "/itineraries", {"title": "M4 manual real-data route",
                                                 "plan": {**plan, "orderedRefs": [required]}})
            draft_path = f"/itineraries/{manual['id']}"
            draft = poll(client, draft_path, lambda value: value["assessment"]["status"] == "complete")
            assert draft["assessment"]["validation"]["status"] == "feasible"
            initial_ms = round((perf_counter() - start) * 1000, 2)
            final = event_ids["final"]
            manual_plan = {**plan, "orderedRefs": [required, final],
                           "selections": {**plan["selections"], "finalRef": final}}
            start = perf_counter()
            updated = body(client.patch(draft_path, json={"expectedDraftVersion": draft["version"], "plan": manual_plan}))
            edited = poll(client, draft_path, lambda value: value["assessment"]["status"] == "complete")
            assert edited["version"] == updated["version"] == draft["version"] + 1
            assert edited["plan"]["orderedRefs"] == [required, final]
            assert edited["assessment"]["validation"]["status"] == "feasible"
            checks["P9"] = {"draftId": draft["id"], "revision": draft["version"], "editedRevision": edited["version"],
                            "saveAndValidateMs": initial_ms, "editAndValidateMs": round((perf_counter() - start) * 1000, 2)}
            open_job, open_ms = test_routes(client, plan)
            routes = open_job["results"]
            assert len(routes) >= 3 and all(route["validation"]["status"] == "feasible" for route in routes)
            venues = {row["event"]["id"]: row["venue"]["id"] for row in event_rows.values()}
            triplets = [group for group in combinations(routes, 3)
                        if all(distinct_routes(a, b, venues) for a, b in combinations(group, 2))]
            assert triplets, "No triplet met the physical-stop and terminal/corridor diversity rule"
            assert all(required in route["orderedRefs"] and excluded not in route["orderedRefs"] for route in routes)
            checks["P7"]["preferredResults"] = sum(preferred in route["orderedRefs"] for route in routes)
            assert checks["P7"]["preferredResults"] > 0
            search = open_job["search"]
            checks["P10"] = {"jobId": open_job["id"], "elapsedMs": open_ms, "outcome": open_job["outcome"],
                             "workload": {key: search[key] for key in ("eligibleCandidates", "admittedCandidates",
                                           "expansions", "feasibleRoutesFound")}, "pins": search["versions"],
                             "routeSignatures": [{
                "resultId": route["id"], "orderedRefs": route["orderedRefs"], "terminalRegion": route["terminalRegion"],
                "corridorCells": route["corridorCells"], "status": route["validation"]["status"],
                "driveSeconds": open_job["routeDetails"][route["id"]]["driveSeconds"],
                "distanceMeters": open_job["routeDetails"][route["id"]]["distanceMeters"],
            } for route in triplets[0]]}
            terminal_plan = {**plan, "selections": {**plan["selections"], "required": [required, final], "finalRef": final}}
            terminal, terminal_ms = test_routes(client, terminal_plan)
            assert terminal["results"] and all(item["orderedRefs"][-1] == final for item in terminal["results"])
            checks["P11"] = {"openJob": open_job["id"], "terminalJob": terminal["id"], "elapsedMs": terminal_ms}
            selected = routes[0]
            original_ledger = selected["ledger"]
            assert original_ledger["netCents"] is not None and original_ledger["billableSeconds"] > 0
            pick = {"jobId": open_job["id"], "resultId": selected["id"], "targetDraftId": None}
            preview = rpc(client, "/itineraries/adopt/preview", pick)
            adopted = rpc(client, "/itineraries/adopt", {**pick, "expectedDraftVersion": None,
                          "previewFingerprint": preview["previewFingerprint"], "idempotencyKey": str(uuid4())})
            adopted_path = f"/itineraries/{adopted['id']}"
            adopted = poll(client, adopted_path, lambda value: value["assessment"]["status"] == "complete")
            assert adopted["assessment"]["ledger"]["netCents"] == original_ledger["netCents"]
            review_path = f"{adopted_path}/revisions/{adopted['version']}"
            initial_review = body(client.get(review_path))
            parking = "parking:" + json.dumps([required["eventId"], None], separators=(",", ":"))
            expense = estimate(client, {"kind": "parking", "expenseLineId": parking, "ref": required}, cents=1250)
            revised, revised_ms = test_routes(client, plan)
            prior = body(client.get(f"/optimization/jobs/{open_job['id']}"))
            assert prior["results"][0]["ledger"] == original_ledger
            repriced = next(route for route in revised["results"] if route["orderedRefs"] == selected["orderedRefs"])
            assert repriced["ledger"]["netCents"] == original_ledger["netCents"] - 1250
            checks["P12"] = {"originalLedgerTotals": {key: original_ledger[key] for key in (
                "workPayCents", "travelPayCents", "reimbursementCents", "operatingCostCents",
                "knownExpenseCents", "netCents", "billableSeconds", "committedSeconds",
            )}, "expenseRevision": expense["version"],
                            "repricedJob": revised["id"], "repricedElapsedMs": revised_ms,
                            "repricedNetCents": repriced["ledger"]["netCents"]}
            reviewed = poll(client, review_path, lambda value: (
                value["currentLedger"] is not None and value["currentLedger"]["netCents"] == repriced["ledger"]["netCents"]
            ))
            assert reviewed["approvedLedger"]["netCents"] == original_ledger["netCents"]
            expired = client.get(f"{adopted_path}/export", params={
                "format": "csv", "revision": initial_review["version"], "reviewToken": initial_review["reviewToken"],
            })
            assert expired.status_code == 409 and expired.json()["code"] == "EXPORT_REVIEW_CHANGED"
            newer = body(client.patch(adopted_path, json={
                "expectedDraftVersion": adopted["version"], "title": "M4 updated evaluation route",
            }))
            assert newer["version"] == adopted["version"] + 1
            exports = {}
            with httpx.Client(base_url=args.api, headers={"Authorization": f"Bearer {token}"}, timeout=25) as reopened:
                assert body(reopened.get(adopted_path))["id"] == adopted["id"]
                conflicting_edit = reopened.patch(adopted_path, json={
                    "expectedDraftVersion": reviewed["version"], "title": "M4 stale edit",
                })
                assert conflicting_edit.status_code == 409
                assert body(reopened.get(adopted_path))["title"] == newer["title"]
                approved = reviewed["approved"]
                net = approved["ledger"]["netCents"]
                for format_name in ("csv", "ics", "html"):
                    params = {"format": format_name, "revision": reviewed["version"], "reviewToken": reviewed["reviewToken"]}
                    response = reopened.get(f"{adopted_path}/export", params=params)
                    if response.status_code == 409:
                        reviewed = body(reopened.get(review_path))
                        params["reviewToken"] = reviewed["reviewToken"]
                        response = reopened.get(f"{adopted_path}/export", params=params)
                    response.raise_for_status()
                    if format_name == "csv":
                        rows = list(csv.DictReader(io.StringIO(response.text)))
                        assert sum(row["Section"] == "Ledger" for row in rows) == len(approved["ledger"]["lines"])
                        assert any(row["Section"] == "Total" and row["Item"] == "Net" and row["Amount cents"] == str(net)
                                   for row in rows)
                    if format_name == "ics":
                        entries = response.text.split("BEGIN:VEVENT")[1:]
                        windows = approved["snapshot"]["workWindows"]
                        assert len(entries) == len(windows) and entries
                        for entry, window in zip(entries, windows):
                            for tag, field in (("DTSTART", "startUtc"), ("DTEND", "endUtc")):
                                expected = datetime.fromisoformat(window[field]).strftime("%Y%m%dT%H%M%SZ")
                                assert f"{tag}:{expected}" in entry
                            assert "LOCATION:" in entry and "Approved validation feasible" in entry.replace("\r\n ", "")
                    if format_name == "html":
                        assert f"<td>Total</td><td>Net</td><td></td><td></td><td></td><td>{net}</td>" in response.text
                    (args.output.parent / f"m4-reviewed-revision.{format_name}").write_bytes(response.content)
                    exports[format_name] = {"sha256": sha256(response.content).hexdigest(), "bytes": len(response.content)}
            checks["P13"] = {"draftId": adopted["id"], "exportedRevision": reviewed["version"],
                            "headRevision": newer["version"], "exportedNetCents": net,
                            "assessmentConflict": expired.status_code, "editConflict": conflicting_edit.status_code,
                            "formats": exports}
    finally:
        args.output.write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
