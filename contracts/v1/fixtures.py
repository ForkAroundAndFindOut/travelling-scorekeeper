"""Synthetic M0 contract instances. Nothing here was retrieved from a provider."""

import json
from pathlib import Path

from .models import MODELS

AS_OF = "2026-10-30T16:00:00Z"
WINDOW = {"fromUtc": "2026-10-31T13:00:00Z", "untilUtc": "2026-11-04T03:00:00Z"}
NETWORK = "synthetic-regional-v1"
RALEIGH = {"latitude": 35.78, "longitude": -78.64}
CORRIDORS = {
    "west": ({"latitude": 35.96, "longitude": -80.01}, 7200, 155000),
    "north": ({"latitude": 37.54, "longitude": -77.43}, 10100, 252000),
    "south": ({"latitude": 34.23, "longitude": -78.02}, 8200, 198000),
}


def point(identifier, coords):
    return {"id": identifier, "point": coords, "coordinateVersion": 1 if identifier else None}


def ref(identifier):
    return {"eventId": identifier}


def event(identifier, venue, start, **changes):
    fixture = {
        "id": identifier, "sportId": "basketball", "leagueId": "synthetic-ncaa",
        "competitionIds": ["synthetic-basketball"], "seasonId": "2026-27", "phase": "regular",
        "kind": "game", "name": f"Synthetic {identifier}", "participants": [
            {"role": "home", "teamId": "synthetic-home", "slotLabel": None},
            {"role": "away", "teamId": None, "slotLabel": "Qualifier 2"},
        ],
        "venueId": venue, "localDate": "2026-11-02", "startUtc": start, "endUtc": None,
        "venueTimeZone": "America/New_York" if venue else None,
        "timeConfidence": "confirmed" if start else "tbd",
        "status": "scheduled", "conditional": False, "neutral": None,
        "sourceUpdatedAt": None, "verifiedAt": AS_OF, "revision": 1,
    }
    return fixture | changes


def road(start, end, seconds, meters, status="ok"):
    return {
        "pair": {"origin": start, "destination": end, "mode": "drive"},
        "status": status, "durationSeconds": seconds, "distanceMeters": meters,
        "source": "synthetic-test", "calculatedAt": AS_OF, "networkVersion": NETWORK,
    }


def coverage(**changes):
    return {
        "competitionId": "synthetic-basketball", "seasonId": "2026-27", "phase": "regular",
        "window": WINDOW, "asOf": AS_OF, "sourceAccess": "pending", "publishedCount": None,
        "reference": None, "referenceVerifiedAt": None, "matchedIds": None,
        "missingIds": None, "extraIds": None, "venueIdCount": None, "venuePointCount": None,
        "confirmedStartCount": None, "complete": False, "fresh": False, "lastGoodAt": None,
    } | changes


def fixture_instances():
    origin = point(None, RALEIGH)
    plan = {
        "origin": origin, "originTimeZone": "America/New_York", "availability": WINDOW,
        "planningTimeZone": "America/New_York", "filters": {},
        "searchScope": {"region": "synthetic-carolinas-virginia"},
        "profileId": None, "orderedRefs": [], "fixedCommitments": [],
        "selections": {"required": [], "preferred": [], "excluded": [], "finalRef": None},
        "action": "generate",
    }
    events = {region: event(f"game-{region}", f"venue-{region}", "2026-11-02T23:00:00Z", neutral=True)
              for region in CORRIDORS}
    estimates = {}
    venues = {}
    for region, (coords, seconds, meters) in CORRIDORS.items():
        destination = point(f"venue-{region}", coords)
        estimates[region] = road(origin, destination, seconds, meters)
        venues[region] = {
            "id": f"venue-{region}", "name": f"Synthetic {region} arena", "locality": None,
            "address": None, "country": "US", "point": coords, "timeZone": "America/New_York",
            "coordinateVersion": 1, "resolution": "matched", "provenance": [f"fixture-{region}"],
        }
    far_point = point("venue-foreign", {"latitude": 51.51, "longitude": -0.13})
    ledger = {
        "financeVersion": "finance-v1", "status": "incomplete",
        "workPayCents": 24000, "travelPayCents": 5000, "reimbursementCents": 1000,
        "grossCents": 30000, "operatingCostCents": 4500, "knownExpenseCents": 0, "netCents": None,
        "billableSeconds": 21600, "committedSeconds": 23400, "netPerCommittedHourCents": None,
        "lines": [{"id": "parking-west", "kind": "parking", "label": "Parking",
                   "amountCents": None, "unit": "USD cents", "valuation": "unknown", "ref": ref("game-west")}],
        "missingLines": [{"expenseLineId": "parking-west", "kind": "parking",
                          "reason": "No permitted parking cost on file", "ref": ref("game-west")}],
        "assumptions": ["Synthetic example"],
    }
    snapshot = {
        "asOf": AS_OF, "dataWatermark": "example-catalog-1",
        "eventRevisions": {value["id"]: 1 for value in events.values()},
        "pointVersions": {value["id"]: 1 for value in venues.values()},
        "roadEstimates": list(estimates.values()), "networkVersion": NETWORK,
        "validatorVersion": "validator-v1", "financeVersion": "finance-v1",
        "profileVersion": "example-profile-1", "objectiveVersion": "objectives-v1",
        "tiePolicyVersion": "ordered-assignment-ref-v1", "rejectedRefs": [],
        "searchLimits": {"maxExpansions": 1000}, "dependencyFingerprint": "test-fingerprint-1",
    }
    validation = {
        "status": "feasible", "validatorVersion": "validator-v1", "timeline": [],
        "legEstimates": [], "assignmentWindows": [], "minimumSlackSeconds": None,
        "metrics": {"drive": 0}, "violations": [], "warnings": [],
    }
    west = estimates["west"]["pair"]["destination"]
    manifest = {
        "sourceId": "synthetic-schedules", "assetVersion": "fixture-1", "competitionId": "synthetic-basketball",
        "seasonId": "2026-27", "phase": "regular", "partition": WINDOW,
        "partitionTimeZone": "America/New_York", "retrievedAt": AS_OF, "sourceUpdatedAt": None,
        "rightsRef": "synthetic-v1", "retentionRef": "synthetic-v1", "coverageState": "complete",
    }
    batch = manifest | {
        "nextCursor": None, "complete": True, "expectedCount": 2, "receivedCount": 2, "warnings": [],
        "observations": [{
            "sourceRef": {"provider": "synthetic-schedules", "entityType": entity, "externalId": external_id},
            "sourceUpdatedAt": None, "rightsRef": "synthetic-v1", "fields": fields,
        } for entity, external_id, fields in [
            ("venue", "old-west-name", {"name": "Synthetic West Forum", "sameVenueAs": "venue-west"}),
            ("event", "raw-game-west", {"startUtc": "2026-11-02T23:00:00Z", "venueId": "old-west-name"}),
        ]],
    }
    cases = [
        ("source-observations", "SourceBatch", batch),
        ("partial-source-observations", "SourceBatch", batch | {
            "complete": False, "coverageState": "capped", "nextCursor": "synthetic-page-2",
            "expectedCount": None, "warnings": ["source cap"],
        }),
        ("import-receipt", "ImportReceipt", manifest | {
            "inserted": 1, "updated": 0, "duplicate": 1, "quarantined": 0, "revisions": 1, "lastGoodAt": AS_OF,
        }),
        *[(f"corridor-{key}", "SportsEvent", value) for key, value in events.items()],
        *[(f"venue-{key}", "Venue", value) for key, value in venues.items()],
        ("same-campus-annex", "Venue", venues["west"] | {
            "id": "venue-annex", "name": "Synthetic campus annex",
            "point": {"latitude": 35.962, "longitude": -80.01}, "provenance": ["fixture-annex"],
        }),
        ("outside-road-venue", "Venue", venues["west"] | {
            "id": "venue-foreign", "name": "Synthetic international venue", "country": "GB",
            "point": far_point["point"], "timeZone": "Europe/London", "provenance": ["fixture-foreign"],
        }),
        ("date-only-unlocated", "SportsEvent", event("game-date-only", None, None)),
        ("golf-parent", "SportsEvent", event("example-open", "venue-west", None, kind="tournament",
            sportId="golf", sessions=[{
                "id": "round-1", "eventId": "example-open", "venueId": "venue-west",
                "localDate": "2026-11-02", "startUtc": "2026-11-02T15:00:00Z",
                "endUtc": None, "timeConfidence": "confirmed",
            }, {
                "id": "round-2", "eventId": "example-open", "venueId": "venue-north",
                "localDate": "2026-11-03", "startUtc": None, "endUtc": None, "timeConfidence": "tbd",
            }])),
        *[(f"road-{key}", "RoadEstimate", value) for key, value in estimates.items()],
        ("reverse-road", "RoadEstimate", road(west, origin, 7800, 159000)),
        ("missing-road", "RoadEstimate", road(origin, west, None, None, "unavailable")),
        ("road-no-route", "RoadEstimate", road(west, estimates["north"]["pair"]["destination"], None, None, "no_route")),
        ("road-outside", "RoadEstimate", road(origin, far_point, None, None, "out_of_coverage")),
        ("open-plan", "PlanInput", plan),
        ("terminal-plan", "PlanInput", plan | {
            "selections": {"required": [ref("game-west")], "preferred": [],
                           "excluded": [ref("game-north")], "finalRef": ref("game-west")},
        }),
        ("unresolved-eligibility", "Eligibility", {
            "ref": ref("game-date-only"), "status": "unresolved", "asOf": AS_OF,
            "reasons": [{"code": "START_UNCONFIRMED", "message": "Start time is unknown"}],
        }),
        ("dst-transition-state", "TransitionState", {
            "location": west, "releaseUtc": "2026-11-01T06:30:00Z",
            "drivingDaySeconds": {"2026-10-31": 3600}, "continuousDriveSeconds": 1800,
            "restHistory": [], "fixedProgress": 0, "requiredProgress": [],
        }),
        ("fixed-flight", "FixedCommitment", {
            "id": "synthetic-flight", "mode": "flight", "fromPoint": RALEIGH,
            "toPoint": {"latitude": 41.98, "longitude": -87.9}, "fromZone": "America/New_York",
            "toZone": "America/Chicago", "departureUtc": "2026-11-01T05:40:00Z",
            "arrivalUtc": "2026-11-01T07:40:00Z", "boardingMarginSeconds": 2700,
            "arrivalMarginSeconds": 1800, "billable": False, "locked": True, "expenseId": "fare-1",
        }),
        ("unknown-coverage", "CatalogCoverage", coverage()),
        ("verified-zero", "CatalogCoverage", coverage(
            sourceAccess="available", publishedCount=0, reference="synthetic-empty-census",
            referenceVerifiedAt=AS_OF, matchedIds=[], missingIds=[], extraIds=[],
            venueIdCount=0, venuePointCount=0, confirmedStartCount=0,
            complete=True, fresh=True, lastGoodAt=AS_OF,
        )),
        ("incomplete-ledger", "Ledger", ledger),
        ("pinned-snapshot", "PlanSnapshot", snapshot),
        ("queued-comparison", "OptimizationJob", {
            "id": "sample-job", "status": "queued", "outcome": None, "snapshot": snapshot,
            "results": [], "presetResults": {}, "incompleteResultIds": [], "reasons": [],
        }),
        ("saved-draft", "ItineraryDraft", {
            "id": "draft-west", "ownerId": "synthetic-owner", "version": 2, "name": "West trip",
            "input": plan, "travelOverrides": [], "assumptions": [], "lastValidation": None, "lastLedger": ledger,
        }),
        ("reviewed-revision", "RevisionReview", {
            "revision": 2, "approvedSnapshot": snapshot, "approvedValidation": validation,
            "approvedLedger": ledger, "assessmentStatus": "pending", "assessedAt": None,
            "currentValidation": None, "currentLedger": None, "reviewToken": "synthetic-review-2",
        }),
        ("adoption", "Adoption", {
            "jobId": "sample-job", "resultId": "result-west", "targetDraftId": None,
            "expectedDraftVersion": None, "previewFingerprint": "test-fingerprint-1",
            "idempotencyKey": "adopt-test-1",
        }),
        ("venue-relocation", "CatalogChange", {
            "dedupeId": "event-west-2", "eventId": "game-west", "venueId": "venue-annex",
            "oldVersion": 1, "newVersion": 2, "changedFields": ["venueId"], "occurredAt": AS_OF,
        }),
    ]
    return cases


def build_fixture():
    models = {model.__name__: model for model in MODELS}
    cases = []
    for name, model, data in fixture_instances():
        value = models[model].model_validate(data)
        cases.append({"name": name, "model": model, "data": value.model_dump(mode="json", by_alias=True)})
    return {"schemaVersion": "v1", "synthetic": True, "cases": cases}


if __name__ == "__main__":
    destination = Path(__file__).with_name("fixtures.json")
    destination.write_text(json.dumps(build_fixture(), indent=2) + "\n", encoding="utf-8", newline="\n")
