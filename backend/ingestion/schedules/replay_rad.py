"""Replay W0's private, hash-pinned NCAA schedule and venue evidence without new requests."""

import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlparse

from .partition import Partition, Retrieval, in_partition, instant, stamp
from .publication import CanonicalPublisher
from .rad import CBBD_HOST, CFBD_HOST, CBBDGames, CFBDGames, _provider_id
from .storage import SQLiteStore, encode


@dataclass(frozen=True)
class _Capture:
    payload: list | dict
    digest: str
    query: dict


def _read(capture_dir, receipts, name, endpoint, clock):
    matches = [item for item in receipts if item["name"] == name]
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one receipt for {name}")
    receipt = matches[0]
    query = urlparse(receipt["query"])
    if f"{query.scheme}://{query.netloc}{query.path}" != endpoint or receipt["http"] != 200:
        raise ValueError(f"Unexpected capture scope or response for {name}")
    seen_at = datetime.fromisoformat(receipt["retrievedAt"].replace("Z", "+00:00"))
    if seen_at.tzinfo is None or seen_at > clock or receipt.get("assembledAt") and instant(receipt["assembledAt"]) > clock:
        raise ValueError(f"Planning clock predates {name}")
    path = capture_dir / (name + ".json")
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError(f"Capture exceeds replay size limit for {name}")
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    if digest != receipt["sha256"] or len(raw) != receipt["bytes"]:
        raise ValueError(f"Capture hash or byte count does not match {name}")
    payload = json.loads(raw)
    records = payload if isinstance(payload, list) else payload["games"]
    if len(records) != receipt["count"]:
        raise ValueError(f"Record count differs from receipt for {name}")
    return _Capture(payload, digest, parse_qs(query.query))


def _known_at(value, clock):
    if not value or instant(value) > clock:
        raise ValueError("Evidence is missing its as-of time or postdates the planning clock")


def _independent_venues(rows, evidence, clock):
    selected = {"cfbd": {}, "cbbd": {}}
    for item in evidence.get("venues", []):
        provider = item["provider"]
        source_id = str(item["sourceVenueId"])
        _known_at(item["knownBy"], clock)
        matches = [row for row in rows[provider] if _provider_id(row.get("id")) == source_id]
        if len(matches) != 1 or matches[0]["name"].casefold() != item["providerName"].casefold():
            raise ValueError("Independent venue evidence does not match exactly one provider row")
        identity_ref, point_ref = item["identityReference"], item["pointReference"]
        if not all(urlparse(ref).scheme == "https" for ref in (identity_ref, point_ref)):
            raise ValueError("Venue evidence requires HTTPS copies of both reference URLs")
        if source_id in selected[provider] or not item.get("point"):
            raise ValueError("Expected one verified point per venue ID")
        selected[provider][source_id] = {
            "evidence": identity_ref, "pointEvidence": point_ref, "point": item["point"],
            "timeZone": item["timeZone"], "country": item["country"],
            "name": item.get("name") or matches[0]["name"],
            "city": item["city"], "region": item["region"],
        }
    return selected


def load_captures(capture_dir, *, start, until, as_of, evidence=None):
    """Return (provider, partition, normalized retrieval) tuples and public-safe provenance."""
    clock = instant(as_of)
    capture_dir = Path(capture_dir)
    receipts = json.loads((capture_dir / "receipts.json").read_bytes())
    endpoints = {
        "cfbd-current": CFBD_HOST + "/games/schedule", "cfbd-venues": CFBD_HOST + "/venues",
        "cbbd-cohort": CBBD_HOST + "/games", "cbbd-venues": CBBD_HOST + "/venues",
    }
    assets = {name: _read(capture_dir, receipts, name, endpoint, clock) for name, endpoint in endpoints.items()}
    football, basketball = assets["cfbd-current"], assets["cbbd-cohort"]
    leagues = {"cfbd": assets["cfbd-venues"].payload, "cbbd": assets["cbbd-venues"].payload}
    verified = _independent_venues(leagues, evidence or {}, clock)
    floor = datetime.combine(start, time.min, timezone.utc)
    ceiling = datetime.combine(until, time.min, timezone.utc)
    window = football.payload["window"]
    if (football.payload["selection"] not in {"active", "explicit"}
            or football.payload["filters"]["classification"] != "fbs"
            or football.payload["filters"].get("conference")
            or not instant(window["startDate"]) <= floor < ceiling <= instant(window["endDate"])):
        raise ValueError("Replay window is outside the captured conference-unfiltered CFBD FBS week")
    captures_from = instant(basketball.query["startDateRange"][0])
    captures_through = instant(basketball.query["endDateRange"][0])
    if (set(basketball.query) != {"season", "startDateRange", "endDateRange"}
            or not captures_from <= floor < ceiling <= captures_through + timedelta(microseconds=1)
            or len(basketball.payload) >= 3000):
        raise ValueError("Replay window is outside the uncapped season-wide CBBD capture")

    cfbd = CFBDGames(None, verified_venues=verified["cfbd"])
    cfbd.asset_version = f"cfbd-capture:{football.digest}:{assets['cfbd-venues'].digest}"
    football_scope = Partition("ncaa-fbs", str(window["year"]), window["seasonType"], start, until)
    if any(row["week"] != window["week"] for row in football.payload["games"]):
        raise ValueError("CFBD capture contains a game from another schedule week")
    if any(row.get("statusCheckedAt") and instant(row["statusCheckedAt"]) > clock
           for row in football.payload["games"]):
        raise ValueError("CFBD status observation postdates the planning clock")
    football_rows = cfbd._normalize_set(football_scope, football.payload["games"], "fbs", weekly=True)
    result = [(cfbd, football_scope, Retrieval(
        "complete", tuple(row for row in football_rows if in_partition(row, football_scope)),
    ))]
    for phase in sorted({row["seasonType"] for row in basketball.payload}):
        scope = Partition("ncaa-mbb", basketball.query["season"][0], phase, start, until)
        phase_rows = [row for row in basketball.payload if row["seasonType"] == phase]
        cbbd = CBBDGames(lambda path, params, rows=phase_rows: rows, verified_venues=verified["cbbd"])
        cbbd.asset_version = f"cbbd-capture:{basketball.digest}:{assets['cbbd-venues'].digest}"
        page = cbbd.fetch_events(scope, None)
        result.append((cbbd, scope, Retrieval(page.status, page.events, warnings=page.warnings)))
    return result, {name: asset.digest for name, asset in assets.items()}


def _reconcile_stops(batches, evidence, clock):
    indexed = {(provider.source_id, row["sourceEventId"]): row
               for provider, _, batch in batches for row in batch.events}
    verified = set()
    for item in evidence.get("stops", []):
        _known_at(item["knownBy"], clock)
        key = item["provider"], str(item["sourceEventId"])
        observation = indexed.get(key)
        if not observation or key in verified or urlparse(item["reference"]).scheme != "https":
            raise ValueError("Independent stop reference is absent, repeated, or lacks a source")
        venue = observation.get("venue") or {}
        if (not observation.get("startUtc") or instant(observation["startUtc"]) != instant(item["startUtc"])
                or venue.get("externalId") != str(item["sourceVenueId"])
                or not venue.get("point") or not venue.get("timeZone")
                or observation["gameStatus"] != "scheduled"):
            raise ValueError("Independent stop start, status, or venue does not match the captured source")
        verified.add(key)
    return dict(Counter(provider for provider, _ in verified))


def replay(store, capture_dir, *, start, until, as_of, evidence=None, publisher=None):
    """Publish private replay facts and return aggregate evidence for W0."""
    batches, hashes = load_captures(capture_dir, start=start, until=until, as_of=as_of, evidence=evidence)
    stops = _reconcile_stops(batches, evidence or {}, instant(as_of))
    publisher = publisher or CanonicalPublisher(store)
    summaries = []
    for provider, scope, batch in batches:
        receipt = publisher.publish(provider, scope, batch, retrieved_at=as_of)
        candidates = [row for row in batch.events if row["gameStatus"] == "scheduled"
                      and row["timeConfidence"] == "confirmed" and (row.get("venue") or {}).get("point")]
        summaries.append({
            "provider": provider.source_id, "partition": scope.as_dict(),
            "receivedCount": len(batch.events), "locatedTimedScheduled": len(candidates),
            "independentStopMatches": stops.get(provider.source_id, 0),
            "status": receipt["status"], "insertCount": receipt["insertCount"],
            "revisionCount": receipt["revisionCount"],
        })
    return {"asOf": as_of, "payloadSha256": hashes, "scopedImports": summaries}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-dir", required=True, type=Path)
    parser.add_argument("--from", dest="start", required=True, type=date.fromisoformat)
    parser.add_argument("--until", required=True, type=date.fromisoformat)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--state", default=":memory:")
    args = parser.parse_args()
    store = SQLiteStore(args.state)
    try:
        evidence = json.loads(args.evidence.read_bytes()) if args.evidence else None
        result = replay(store, args.capture_dir, start=args.start, until=args.until, as_of=args.as_of, evidence=evidence)
        print(encode(result))
        return int(any(row["status"] not in {"complete", "superseded"} for row in result["scopedImports"]))
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(encode({"status": "failed", "message": str(error)}), file=sys.stderr)
        return 2
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
