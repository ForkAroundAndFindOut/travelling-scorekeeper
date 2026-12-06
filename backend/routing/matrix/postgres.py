"""Private PostgreSQL cache for rights-compatible road estimates."""

import hashlib
import json
from dataclasses import asdict
from datetime import timezone

from backend.routing.matrix.models import Estimate, Snap
from backend.routing.matrix.service import CacheKey


def digest(key: CacheKey) -> str:
    serialized = json.dumps((*key[:-1], asdict(key[-1])), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class PostgresEstimateCache:
    """connect() returns a psycopg connection or pool connection context."""

    def __init__(self, connect):
        self.connect = connect

    def get_many(self, keys):
        by_digest = {digest(key): key for key in keys}
        if not by_digest:
            return {}
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT cache_key, base_seconds, base_meters, calculated_at, expires_at, snaps
                   FROM routing_travel_edge WHERE cache_key = ANY(%s)""", (list(by_digest),),
            ).fetchall()
        estimates = {}
        for digest_key, seconds, meters, calculated_at, expires_at, snaps in rows:
            key = by_digest[digest_key]
            endpoints = tuple(Snap(tuple(item["input_coordinate"]), tuple(item["coordinate"]), item["hint"])
                              for item in snaps)
            estimates[key] = Estimate(key[-1], "ok", seconds, meters, key[0], calculated_at.astimezone(timezone.utc),
                                      key[2], snaps=endpoints,
                                      expires_at=expires_at.astimezone(timezone.utc) if expires_at else None)
        return estimates

    def put_many(self, estimates):
        if not estimates:
            return
        rows = []
        for key, estimate in estimates.items():
            if estimate.status != "ok" or estimate.snaps is None:
                raise ValueError("only successful pinned estimates are durable")
            rows.append((digest(key), *key[:-1], estimate.base_seconds, estimate.base_meters,
                         estimate.calculated_at, estimate.expires_at, json.dumps([asdict(snap) for snap in estimate.snaps])))
        with self.connect() as connection, connection.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO routing_travel_edge
                   (cache_key, provider, profile, network_version, mode,
                    base_seconds, base_meters, calculated_at, expires_at, snaps)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                   ON CONFLICT (cache_key) DO UPDATE SET
                       base_seconds = EXCLUDED.base_seconds, base_meters = EXCLUDED.base_meters,
                       calculated_at = EXCLUDED.calculated_at, expires_at = EXCLUDED.expires_at,
                       snaps = EXCLUDED.snaps
                   WHERE routing_travel_edge.expires_at <= EXCLUDED.calculated_at
                         AND routing_travel_edge.calculated_at <= EXCLUDED.calculated_at""",
                rows,
            )
