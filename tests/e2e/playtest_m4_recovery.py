"""Replay simulated source failures and changes against a private copy of the joined M4 database."""

import argparse
from dataclasses import replace
from datetime import date
import json
from pathlib import Path
import re

from fastapi.testclient import TestClient

from backend.catalog.integration import create_services
from backend.ingestion.schedules.partition import Retrieval
from backend.ingestion.schedules.replay_rad import load_captures
from backend.platform.app import create_app
from backend.platform.config import Settings
from backend.platform.domain_routes import runtime_services
from backend.platform_queue import dispatch_notice, record_notice, run_once


def finish_pending(engine, services):
    for _ in range(200):
        with engine.begin() as connection:
            notice = dispatch_notice(connection, services.notices)
        job = run_once(engine, services.jobs)
        if not (notice or job):
            return
    raise RuntimeError("The test copy did not drain within 200 worker iterations")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-dir", required=True, type=Path)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--proof", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    settings = Settings.from_env()
    if settings.mode != "private" or not re.search(r"/scorekeeper_m4_recovery(?:_v\d+)?$", settings.database_url or ""):
        parser.error("Use a dedicated scorekeeper_m4_recovery database restored from the joined pilot")
    settings = replace(settings, planning_clock="2026-12-04T06:30:00Z")
    proof = json.loads(args.proof.read_bytes())
    required, = proof["checks"]["P7"]["required"]
    manual_id = proof["checks"]["P9"]["draftId"]
    cohorts, _ = load_captures(args.capture_dir, start=date(2026, 12, 4), until=date(2026, 12, 7),
                               as_of=proof["planningClock"], evidence=json.loads(args.evidence.read_bytes()))
    provider, scope, batch = next(value for value in cohorts if value[0].source_id == "cbbd" and value[2].events)
    duke = next(row for row in batch.events if row["sourceEventId"] == "373030")
    football = next(value[2] for value in cohorts if value[0].source_id == "cfbd")
    arlington = next(row["venue"] for row in football.events if row["sourceEventId"] == "401869533")
    destination = {**arlington, "externalId": "private-recovery-relocation"}

    app = create_app(settings, register_domains=True)
    engine = app.state.engine
    services = runtime_services(settings, engine)
    publisher, _ = create_services(engine, record_notice=record_notice)
    headers = {"Authorization": f"Bearer {settings.token}"}
    event_path = "/events/" + required["eventId"]
    draft_path = "/itineraries/" + manual_id
    with TestClient(app, headers=headers) as client:
        finish_pending(engine, services)
        before = client.get(event_path).raise_for_status().json()
        initial = client.get(draft_path).raise_for_status().json()
        original = initial["approved"]
        assert initial["assessment"]["validation"]["status"] == "feasible"
        reports = {}
        for minute, status in ((18, "failed"), (19, "capped"), (20, "partial")):
            report = publisher.publish(provider, scope, Retrieval(status), retrieved_at=f"2026-12-04T06:{minute}:00Z")
            assert report["status"] == status and report["revisionCount"] == 0
            assert client.get(event_path).raise_for_status().json()["event"]["revision"] == before["event"]["revision"]
            reports[status] = {"lastGoodAt": report["lastGoodAt"], "revisions": report["revisionCount"]}
        relocated = {**duke, "venue": destination, "sourceVenueId": destination["externalId"]}
        changes = [
            ("start_unconfirmed", {**duke, "startUtc": None, "endUtc": None, "timeConfidence": "tbd"},
             "infeasible", {"TIME_UNCONFIRMED", "REQUIRED_CONFLICT"}),
            ("start_confirmed", duke, "feasible", set()),
            ("relocation", relocated, "infeasible", {"OUT_OF_COVERAGE", "REQUIRED_CONFLICT"}),
            ("cancellation", {**relocated, "gameStatus": "cancelled", "statusEvidence": "synthetic:private-cancellation-rehearsal"},
             "infeasible", {"EVENT_CANCELLED", "REQUIRED_CONFLICT"}),
        ]
        generation = initial["assessmentGeneration"]
        for offset, (change, observation, expected_status, expected_reasons) in enumerate(changes):
            event = {**observation, "sourceUpdatedAt": f"2026-12-04T06:{21 + 2 * offset}:00Z"}
            correction = replace(batch, events=tuple(event if row is duke else row for row in batch.events),
                                 source_updated_at=event["sourceUpdatedAt"])
            changed_at = f"2026-12-04T06:{22 + 2 * offset}:00Z"
            report = publisher.publish(provider, scope, correction, retrieved_at=changed_at)
            assert report["status"] == "complete" and report["revisionCount"] == 1
            stale = client.get(draft_path).raise_for_status().json()
            assert stale["assessment"]["freshness"] == "stale" and stale["reviewRequired"]
            assert stale["approved"] == original
            finish_pending(engine, services)
            current = client.get(event_path).raise_for_status().json()
            draft = client.get(draft_path).raise_for_status().json()
            assert current["event"]["revision"] == before["event"]["revision"] + offset + 1
            assert (current["venue"]["id"] == before["venue"]["id"]) == change.startswith("start_")
            assert current["event"]["timeConfidence"] == event["timeConfidence"]
            assert current["event"]["status"] == event["gameStatus"]
            assert required in draft["plan"]["selections"]["required"] == initial["plan"]["selections"]["required"]
            assert draft["approved"] == original
            assert draft["assessmentGeneration"] > generation
            generation = draft["assessmentGeneration"]
            assessment = draft["assessment"]
            assert assessment["status"] == "complete"
            reasons = [reason["code"] for reason in assessment["validation"]["violations"]]
            assert assessment["validation"]["status"] == expected_status
            assert set(reasons) == expected_reasons
            reports[change] = {"eventRevision": current["event"]["revision"], "venueId": current["venue"]["id"],
                               "timeConfidence": current["event"]["timeConfidence"], "assessmentGeneration": generation,
                               "staleBeforeReassessment": True,
                               "status": assessment["validation"]["status"], "reasonCodes": reasons}
    args.output.write_text(json.dumps(reports, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
