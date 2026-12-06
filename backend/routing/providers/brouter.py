"""Directed driving legs from a private BRouter car graph."""

from dataclasses import replace
from functools import lru_cache
from json import load
from math import asin, cos, radians, sin, sqrt
from threading import BoundedSemaphore
from time import monotonic
from urllib.parse import urlencode
from urllib.request import urlopen

from backend.routing.geometry.service import LegGeometry
from backend.routing.matrix.models import Estimate, Point, Snap
from backend.routing.providers.osrm import quantity


def fetch(url, timeout):
    with urlopen(url, timeout=timeout) as response:
        return load(response)


def snap_distance(a, b):
    lon1, lat1, lon2, lat2 = map(radians, (*a, *b))
    term = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 12_742_000 * asin(sqrt(min(term, 1)))


class BRouter:
    source = "brouter"
    geometry_version = "brouter-geojson-v1"

    def __init__(self, base_url, *, request=fetch):
        self.url = base_url.rstrip("/") + "/brouter"
        self.request = request
        self.slots = BoundedSemaphore(2)
        self.cached_route = lru_cache(maxsize=96)(self._route)

    def _route(self, origin, destination, timeout):
        query = urlencode({
            "lonlats": "|".join(f"{x:.7f},{y:.7f}" for x, y in (origin, destination)),
            "profile": "car-fast", "format": "geojson", "alternativeidx": 0,
        })
        if not self.slots.acquire(timeout=1):
            raise TimeoutError("BRouter is busy")
        try:
            feature = self.request(f"{self.url}?{query}", timeout)["features"][0]
        finally:
            self.slots.release()
        shape, facts = feature["geometry"], feature["properties"]
        coordinates = [tuple(point[:2]) for point in shape["coordinates"]]
        if shape["type"] != "LineString" or len(coordinates) < 2:
            raise ValueError("invalid BRouter geometry")
        for longitude, latitude in coordinates:
            Point(latitude, longitude, "geometry")
        seconds = quantity(float(facts["total-time"]))
        meters = quantity(float(facts["track-length"]))
        return seconds, meters, coordinates

    def estimates(self, pairs, network_version, now):
        deadline = monotonic() + 22
        results = {}
        for pair in dict.fromkeys(pairs):
            ends = pair.origin.coordinates, pair.destination.coordinates
            seconds = meters = snaps = None
            status, reason = "unavailable", "BROUTER_TIMEOUT"
            try:
                if monotonic() < deadline:
                    seconds, meters, coordinates = self.cached_route(*ends, 10)
                    snapped = coordinates[0], coordinates[-1]
                    if any(snap_distance(a, b) > 350 for a, b in zip(ends, snapped)):
                        status, reason = "out_of_coverage", "SNAP_TOO_FAR"
                        seconds = meters = None
                    else:
                        status, reason = "ok", None
                        snaps = tuple(Snap(a, b, "brouter") for a, b in zip(ends, snapped))
            except (OSError, ValueError, TypeError, KeyError, IndexError):
                reason = "BROUTER_CONNECTION_UNAVAILABLE"
            results[pair] = Estimate(pair, status, seconds, meters, self.source,
                                     now, network_version, reason, snaps)
        return results

    def shape(self, estimate):
        leg = LegGeometry(estimate, estimate.status, None, self.geometry_version, estimate.reason)
        if estimate.status != "ok" or not estimate.snaps:
            return leg
        try:
            seconds, meters, coordinates = self.cached_route(*(snap.input_coordinate for snap in estimate.snaps), 10)
            if ((seconds, meters) != (estimate.base_seconds, estimate.base_meters)
                    or (coordinates[0], coordinates[-1]) != tuple(snap.coordinate for snap in estimate.snaps)):
                return replace(leg, status="unavailable", reason="ROAD_GEOMETRY_CHANGED")
            return replace(leg, geojson={"type": "LineString", "coordinates": coordinates})
        except (OSError, ValueError, TypeError, KeyError, IndexError):
            return replace(leg, status="unavailable", reason="BROUTER_CONNECTION_UNAVAILABLE")
