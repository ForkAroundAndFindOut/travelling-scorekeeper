"""Sparse, ordered matrix retrieval with process-local request coalescing."""

from collections import OrderedDict
from concurrent.futures import Future
from datetime import datetime, timezone
from threading import Lock
from typing import Iterable, Mapping, Protocol

from backend.routing.matrix.models import Coverage, Estimate, Point, Snap, TravelPair
from backend.routing.providers.osrm import Osrm, ProviderFailure, quantity

CacheKey = tuple[str, str, str, str, TravelPair]


class EstimateCache(Protocol):
    def get_many(self, keys: Iterable[CacheKey]) -> dict[CacheKey, Estimate]: ...
    def put_many(self, estimates: Mapping[CacheKey, Estimate]) -> None: ...


class MemoryEstimateCache:
    def __init__(self, capacity=4096):
        if capacity < 1:
            raise ValueError("cache capacity must be positive")
        self.capacity = capacity
        self.entries: OrderedDict[CacheKey, Estimate] = OrderedDict()

    def get_many(self, keys):
        hits = {}
        for key in keys:
            if key in self.entries:
                hits[key] = self.entries[key]
                self.entries.move_to_end(key)
        return hits

    def put_many(self, estimates):
        for key, estimate in estimates.items():
            self.entries[key] = estimate
            self.entries.move_to_end(key)
            if len(self.entries) > self.capacity:
                self.entries.popitem(last=False)


class TravelEstimator:
    def __init__(self, provider: Osrm, coverage: Coverage, *,
                 cache: EstimateCache | None = None, fallback=None,
                 clock=lambda: datetime.now(timezone.utc)):
        self.provider = provider
        self.coverage = coverage
        self.fallback = fallback
        self.clock = clock
        self.cache = MemoryEstimateCache() if cache is None else cache
        self._lock = Lock()
        self._pending: dict[CacheKey, Future] = {}

    def estimate(self, pairs: Iterable[TravelPair], network_version: str) -> tuple[Estimate, ...]:
        estimates = self._estimate(pairs, network_version)
        if self.fallback is None:
            return estimates
        missing = [edge.pair for edge in estimates if edge.reason == "OUTSIDE_SERVICE_POLYGON"]
        fallback = self.fallback.estimates(missing, network_version, self.clock())
        return tuple(fallback.get(edge.pair, edge) for edge in estimates)

    def _estimate(self, pairs: Iterable[TravelPair], network_version: str) -> tuple[Estimate, ...]:
        pairs = tuple(pairs)
        now = self.clock()
        if network_version != self.provider.network_version:
            return tuple(Estimate(pair, "unavailable", None, None, self.provider.source, now,
                                  network_version, "NETWORK_VERSION_UNAVAILABLE") for pair in pairs)

        keys = [(self.provider.source, self.provider.profile, network_version, pair.mode, pair)
                for pair in pairs]
        owned, futures = {}, {}
        with self._lock:
            distinct = tuple(dict.fromkeys(keys))
            hits = self.cache.get_many(distinct)
            for key in distinct:
                hit = hits.get(key)
                if hit is not None and hit.is_current(now):
                    future = Future()
                    future.set_result(hit)
                else:
                    future = self._pending.get(key)
                    if future is None:
                        future = self._pending[key] = Future()
                        owned[key] = future
                futures[key] = future

        if owned:
            try:
                results = self._calculate([key[-1] for key in owned], now)
                with self._lock:
                    self.cache.put_many({key: result for key, result in zip(owned, results)
                                         if result.status == "ok" and result.source != "same_location"})
                    for key, result in zip(owned, results):
                        owned[key].set_result(result)
            except BaseException as error:
                for future in owned.values():
                    if not future.done():
                        future.set_exception(error)
                raise
            finally:
                with self._lock:
                    for key in owned:
                        self._pending.pop(key)
        return tuple(futures[key].result() for key in keys)

    def geometry(self, ordered_points: Iterable[Point], network_version: str):
        from backend.routing.geometry.service import geometry

        return geometry(self, tuple(ordered_points), network_version)

    def geometry_for_estimate(self, estimate):
        from backend.routing.geometry.service import geometry_for_estimate

        if self.fallback is not None and estimate.source == self.fallback.source:
            return self.fallback.shape(estimate)
        return geometry_for_estimate(self.provider, estimate)

    def _calculate(self, pairs, now):
        provider = self.provider

        def result(pair, status, seconds=None, meters=None, *, reason=None, snaps=None, source=None):
            return Estimate(pair, status, seconds, meters, source or provider.source, now,
                            provider.network_version, reason, snaps)

        resolved, points, table_pairs = {}, {}, []
        for pair in pairs:
            if pair.origin.coordinates == pair.destination.coordinates:
                resolved[pair] = result(pair, "ok", 0, 0, source="same_location")
                continue
            if not all(self.coverage.contains(point) for point in (pair.origin, pair.destination)):
                resolved[pair] = result(pair, "out_of_coverage", reason="OUTSIDE_SERVICE_POLYGON")
                continue
            for point in (pair.origin, pair.destination):
                if point.coordinates not in points:
                    try:
                        points[point.coordinates] = provider.snap(point)
                    except ProviderFailure as error:
                        points[point.coordinates] = error
            endpoints = tuple(points[point.coordinates] for point in (pair.origin, pair.destination))
            failures = [snap for snap in endpoints if isinstance(snap, ProviderFailure)]
            if failures:
                failure = min(failures, key=lambda error: error.status != "out_of_coverage")
                resolved[pair] = result(pair, failure.status, reason=failure.reason)
                continue
            table_pairs.append((pair, *endpoints))

        def table(batch):
            endpoints = list(dict.fromkeys(snap for _, a, b in batch for snap in (a, b)))
            indices = {snap: i for i, snap in enumerate(endpoints)}
            # OSRM requires two coordinates, including distinct canonical points at one input.
            if len(endpoints) == 1:
                endpoints.append(endpoints[0])
            sources = list(dict.fromkeys(indices[a] for _, a, _ in batch))
            destinations = list(dict.fromkeys(indices[b] for _, _, b in batch))
            rows = {index: i for i, index in enumerate(sources)}
            cols = {index: i for i, index in enumerate(destinations)}
            try:
                response = provider.table(endpoints, sources, destinations)
            except ProviderFailure as error:
                if len(batch) > 1 and error.reason in {"SNAP_NOT_FOUND", "OSRM_NoTable"}:
                    mid = len(batch) // 2
                    table(batch[:mid])
                    table(batch[mid:])
                    return
                for pair, _, _ in batch:
                    resolved[pair] = (result(pair, "no_route", reason="DISCONNECTED")
                                      if error.reason == "OSRM_NoTable"
                                      else result(pair, error.status, reason=error.reason))
                return

            for pair, a, b in batch:
                i, j = rows[indices[a]], cols[indices[b]]
                try:
                    if [i, j] in response.get("fallback_speed_cells", ()):
                        raise ValueError("OSRM returned estimated straight-line fallback")
                    if (tuple(response["sources"][i]["location"]) != a.coordinate
                            or tuple(response["destinations"][j]["location"]) != b.coordinate):
                        resolved[pair] = result(pair, "unavailable", reason="SNAP_MISMATCH")
                        continue
                    seconds = response["durations"][i][j]
                    meters = response["distances"][i][j]
                    if (seconds is None) != (meters is None):
                        raise ValueError("inconsistent null cells")
                    resolved[pair] = (result(pair, "no_route", reason="DISCONNECTED")
                                      if seconds is None else result(
                                          pair, "ok", quantity(seconds), quantity(meters), snaps=(a, b)))
                except (KeyError, IndexError, ValueError, TypeError):
                    resolved[pair] = result(pair, "unavailable", reason="OSRM_BAD_TABLE_CELL")

        batch, endpoints = [], set()
        for entry in table_pairs:
            _, source, destination = entry
            if len(endpoints | {source, destination}) > provider.max_coordinates:
                table(batch)
                batch, endpoints = [], set()
            batch.append(entry)
            endpoints.update((source, destination))
        if batch:
            table(batch)
        return [resolved[pair] for pair in pairs]
