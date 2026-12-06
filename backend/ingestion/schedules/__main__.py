"""One-shot ingestion runner. Use the package with `python -m`."""

import argparse
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from uuid import uuid4

from .fixture import FixtureProvider
from .nflverse import NFLverseRelease
from .partition import Retrieval, instant, partitions, retrieve, stamp
from .publication import CanonicalPublisher
from .storage import SQLiteStore, encode


_REGISTRY = Path(__file__).resolve().parents[1] / "config" / "competitions.yaml"


def registry():
    # The checked-in YAML uses the JSON subset, requiring no CLI dependencies.
    data = json.loads(_REGISTRY.read_text(encoding="utf-8"))
    items = data["competitions"]
    indexed = {entry["id"]: entry for entry in items}
    if data["schemaVersion"] != 1 or len(indexed) != len(items):
        raise ValueError("Invalid or duplicate competition registry entries")
    return indexed


def _cli(args):
    entries = registry()
    if set(args.competition or ()) - set(entries):
        raise ValueError("Unknown competition ID")
    options = {key for key, entry in entries.items()
               if (not args.competition or key in args.competition)
               and (not args.priority or entry["priority"] in args.priority)}
    if not (args.fixture or args.nflverse_csv):
        rows = [{**entries[key], "state": "disabled"} for key in sorted(options)]
        print(encode({"event": "source_access", "competitions": rows}))
        return 1
    fixed_clock = instant(args.clock) if args.clock else None
    clock = lambda: fixed_clock or datetime.now(timezone.utc)
    today = clock().date()
    if args.command == "backfill" and (not args.start or not args.until):
        raise ValueError("Backfill requires explicit --from and --until dates")
    start, stop = args.start or today, args.until or (today + timedelta(days=365))
    if start >= stop:
        raise ValueError("Expected --from before --until")
    if args.fixture:
        source = FixtureProvider(args.fixture)
        scopes = {
            (scope["competitionId"], scope["seasonId"], scope["phase"])
            for item in source.scopes for scope in [item["scope"]]
            if scope["competitionId"] in options and (not args.season or scope["seasonId"] == args.season)
            and (not args.phase or scope["phase"] in args.phase)
        }
        independent_reference = source.reference
    else:
        if "nfl" not in options or args.competition and options != {"nfl"}:
            raise ValueError("The NFLverse release can only import the NFL competition")
        if not (args.asset_sha256 and args.source_as_of and args.season):
            raise ValueError("--nflverse-csv requires --asset-sha256, --source-as-of and --season")
        if args.nflverse_csv.stat().st_size > 8 * 1024 * 1024:
            raise ValueError("NFLverse release exceeds the configured file size limit")
        source = NFLverseRelease(
            args.nflverse_csv.read_bytes(), expected_sha256=args.asset_sha256,
            source_updated_at=args.source_as_of,
        )
        scopes = {("nfl", args.season, phase) for phase in args.phase or ("preseason", "regular", "postseason")}
        independent_reference = lambda scope: None
    if not scopes:
        raise ValueError("No synthetic fixture partitions match the requested filters")
    if args.due_only and args.state == ":memory:":
        raise ValueError("--due-only requires a durable --state path")
    store = SQLiteStore(args.state)
    try:
        publisher = CanonicalPublisher(store)
        failure = False
        for competition, season, phase in sorted(scopes):
            for scope in partitions(competition, season, phase, start, stop):
                lease_id = str(uuid4())
                acquisition = publisher.acquire(
                    source, scope, now=stamp(clock()), lease_id=lease_id, due_only=args.due_only,
                )
                if acquisition != "acquired":
                    print(encode({"event": "partition_skipped", "partition": scope.as_dict(),
                                  "status": acquisition}))
                    continue
                try:
                    result = retrieve(source, scope)
                except (OSError, ValueError, TypeError, KeyError):
                    result = Retrieval("failed", warnings=("fixture retrieval failed",))
                receipt = publisher.publish(source, scope, result, retrieved_at=stamp(clock()),
                                            reference=independent_reference(scope), lease_id=lease_id)
                print(encode({"event": "import_receipt", **receipt}))
                failure |= receipt["status"] not in {"complete", "unpublished"}
        if args.sink == "jsonl":
            with store.transaction() as state:
                for kind in ("catalog_coverage", "event"):
                    for body in state.all(kind):
                        print(encode({"event": kind, "data": body}))
        return int(failure)
    finally:
        store.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("fetch", "backfill"))
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--fixture", type=Path)
    source.add_argument("--nflverse-csv", type=Path, help="operator-held distributed schedules artifact")
    parser.add_argument("--asset-sha256")
    parser.add_argument("--source-as-of", help="source release modification timestamp in RFC 3339 UTC")
    parser.add_argument("--competition", action="append")
    parser.add_argument("--priority", action="append", choices=("P0", "P1", "P2", "P3", "Future"))
    parser.add_argument("--season")
    parser.add_argument("--phase", action="append")
    parser.add_argument("--from", dest="start", type=date.fromisoformat)
    parser.add_argument("--until", type=date.fromisoformat)
    parser.add_argument("--due-only", action="store_true")
    parser.add_argument("--sink", choices=("jsonl", "sqlite"), default="jsonl")
    parser.add_argument("--state", default=":memory:", help="standalone SQLite checkpoint and catalog")
    parser.add_argument("--clock", help="fixed RFC 3339 test clock")
    args = parser.parse_args()
    if args.sink == "sqlite" and args.state == ":memory:":
        parser.error("SQLite sink requires a durable --state path")
    try:
        return _cli(args)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(encode({"event": "configuration_error", "message": str(error)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
