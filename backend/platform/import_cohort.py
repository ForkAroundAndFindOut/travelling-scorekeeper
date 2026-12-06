"""Publish the authorized NCAA capture into a private evaluation database."""

import argparse
from datetime import date
import json
import os
from pathlib import Path

from sqlalchemy import create_engine

from backend.catalog.integration import create_services
from backend.ingestion.schedules.replay_rad import replay
from backend.platform_queue import record_notice


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-dir", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    parser.add_argument("--until", type=date.fromisoformat, required=True)
    parser.add_argument("--as-of", required=True)
    args = parser.parse_args()
    dsn = os.environ.get("DATABASE_URL")
    if not dsn or os.environ.get("SCOREKEEPER_MODE") != "private":
        parser.error("Set DATABASE_URL for the evaluation database and SCOREKEEPER_MODE=private")
    evidence = json.loads(args.evidence.read_bytes())
    engine = create_engine(dsn, pool_pre_ping=True, hide_parameters=True)
    try:
        publisher, reader = create_services(engine, record_notice=record_notice)
        if any(item["rightsReference"].startswith("Synthetic") for item in reader.health_facts()["events"]):
            parser.error("Use a separate evaluation database from the synthetic catalog")
        result = replay(
            reader.store, args.capture_dir, start=args.start, until=args.until,
            as_of=args.as_of, evidence=evidence, publisher=publisher,
        )
        print(json.dumps(result, sort_keys=True))
        return int(any(row["status"] not in {"complete", "superseded"} for row in result["scopedImports"]))
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
