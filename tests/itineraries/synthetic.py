"""Fabricated event, road, finance, and optimizer inputs. No provider data."""

import json

from backend.itineraries.model import Problem, clone, encode
from backend.itineraries.repository import Repository
from backend.itineraries.service import Frozen, Itineraries


def ref(event_id):
    return {"eventId": event_id}


def sample_plan(*ids, final=None):
    return {
        "orderedRefs": [ref(identifier) for identifier in ids],
        "selections": {"required": [ref(ids[0])] if ids else [], "preferred": [], "excluded": [],
                       "finalRef": ref(final) if final else None},
        "origin": {"id": None, "point": {"latitude": 35.78, "longitude": -78.64}, "coordinateVersion": None},
        "originTimeZone": "America/New_York",
        "availability": {"fromUtc": "2026-12-05T12:00:00Z", "untilUtc": "2026-12-06T04:00:00Z"},
        "planningTimeZone": "America/New_York",
        "action": "generate", "filters": {}, "searchScope": {"region": "synthetic-carolinas-virginia"},
        "profileId": None,
    }


class SyntheticAssessor:
    def __init__(self):
        self.events = {
            "synthetic-a": {"version": 1, "venueId": "synthetic-gym", "label": "=1+1 <Arena>",
                            "location": "Gym, East; door\nA", "status": "scheduled",
                            "startUtc": "2026-12-05T16:15:00Z", "endUtc": "2026-12-05T19:00:00Z"},
            "synthetic-b": {"version": 1, "venueId": "synthetic-park", "label": "Synthetic evening",
                            "location": "West field", "status": "scheduled",
                            "startUtc": "2026-12-05T20:00:00Z", "endUtc": "2026-12-05T23:05:00Z"},
            "synthetic-tbd": {"version": 1, "venueId": "synthetic-park", "label": "Synthetic TBD",
                              "status": "scheduled"},
        }
        self.permissions = True

    def freeze(self, tx, owner, revision):
        plan = revision["plan"]
        stops = [{"assignmentRef": item, **self.events.get(item["eventId"], {
            "version": 0, "venueId": None, "label": item["eventId"], "status": "missing",
        })} for item in plan["orderedRefs"]]
        pins = {
            "schemaVersion": "v1", "networkVersion": "synthetic-roads-v1", "validatorVersion": "synthetic-validator-v1",
            "financeVersion": "synthetic-prices-v1", "profileVersion": "synthetic-profile-v1",
            "eventRevisions": {item["assignmentRef"]["eventId"]: item["version"] for item in stops},
            "expenses": revision.get("expenses", []),
        }
        projection = {
            "stops": stops, "workWindows": stops, "travel": [{"label": "Synthetic road leg", "unit": "seconds",
                                                             "detail": "Baseline synthetic distance"}] if len(stops) > 1 else [],
            "assumptions": ["Synthetic, unconfirmed work"],
        }
        return Frozen(clone(pins), {"snapshot": clone(projection), "exportPermissions": {
            "allowedAssignments": [item["assignmentRef"] for item in stops] if self.permissions else [],
            "includeItineraryDetails": self.permissions, "includeFinancials": self.permissions,
        }}, {"venue": [item["venueId"] for item in stops if item["venueId"]]})

    def assess(self, view, frozen):
        snapshot = frozen.facts["snapshot"]
        stops = snapshot["stops"]
        timed = [stop for stop in stops if stop.get("startUtc")]
        timeline = [{"kind": "work", "displayZone": "America/New_York", "ref": stop["assignmentRef"],
                     "startUtc": stop["startUtc"], "endUtc": stop["endUtc"]} for stop in timed]
        violations = [{"code": "required_" + stop["status"], "message": "Assignment " + stop["status"],
                       "refs": [stop["assignmentRef"]]} for stop in stops if stop["status"] != "scheduled"]
        if len(stops) >= 2 and stops[0]["venueId"] == "synthetic-remote":
            violations.append({"code": "insufficient_gap", "message": "Relocation breaks the downstream connection",
                               "refs": [stop["assignmentRef"] for stop in stops[:2]]})
        parking = next((line for line in view["expenses"] if line["lineId"] == "parking-a"), None)
        cost = parking["amountCents"] if parking else None
        status = "infeasible" if violations else "feasible" if timed else "indeterminate"
        ledger = {
            "financeVersion": "synthetic-prices-v1", "status": "estimated" if parking else "incomplete",
            "grossCents": 14477, "netCents": None if cost is None else 14477 - cost,
            "lines": [
                {"id": "work-a", "label": "Projected <work>", "amountCents": 14477, "valuation": "forecast"},
                {"id": "parking-a", "label": "Parking", "amountCents": cost,
                 "valuation": parking["status"] if parking else "unknown", "unit": "USD cents"},
            ],
            "missingLines": [] if cost is not None else [
                {"expenseLineId": "parking-a", "kind": "parking", "reason": "Parking price unknown",
                 "ref": ref("synthetic-a")},
            ],
        } if stops else None
        return {"validation": {"status": status, "timeline": timeline, "violations": violations,
                               "minimumSlackSeconds": 900 if timed and not violations else None},
                "ledger": ledger, "snapshot": snapshot}


def fixture(path):
    assessor = SyntheticAssessor()
    repo = Repository.sqlite(str(path))
    repo.initialize_fixture()
    with repo.transaction() as tx:
        tx.write("CREATE TABLE synthetic_pending (payload TEXT NOT NULL)")

    def enqueue(tx, job):
        tx.write("INSERT INTO synthetic_pending VALUES (?)", encode(job))

    original = sample_plan("synthetic-a", "synthetic-b")
    result = {"plan": original, "title": "Synthetic optimized trip", "pins": {
        "eventRevisions": {"synthetic-a": 1, "synthetic-b": 1}, "networkVersion": "synthetic-roads-v1",
        "schemaVersion": "v1", "validatorVersion": "synthetic-validator-v1", "financeVersion": "synthetic-prices-v1",
        "profileVersion": "synthetic-profile-v1", "expenses": [],
    }}

    def load_result(tx, owner, job_id, result_id):
        if (owner, job_id, result_id) != ("synthetic-owner", "synthetic-job", "synthetic-result"):
            raise Problem(404, "OPTIMIZATION_RESULT_NOT_FOUND", "The suggestion was not found.")
        return result

    service = Itineraries(repo, assessor, enqueue=enqueue, results=load_result)

    def jobs():
        with repo.transaction() as tx:
            return [json.loads(row[0]) for row in tx.rows("SELECT payload FROM synthetic_pending ORDER BY rowid")]

    return service, assessor, jobs
