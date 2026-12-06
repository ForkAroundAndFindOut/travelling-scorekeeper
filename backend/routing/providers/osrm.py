"""OSRM transport and response interpretation for a pinned private graph."""

import json
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from backend.routing.matrix.models import Point, Snap, Status


class ProviderFailure(Exception):
    def __init__(self, status: Status, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


def fetch_json(url: str, timeout: float) -> dict:
    try:
        with urlopen(url, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as error:
        with error:
            if error.code == 400:
                return json.load(error)
        raise


def quantity(value: float) -> int:
    if type(value) not in (int, float) or not isfinite(value) or value < 0:
        raise ValueError("invalid OSRM quantity")
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


class Osrm:
    source = "osrm"

    def __init__(self, base_url: str, network_version: str, *, profile="driving",
                 snap_meters=200, timeout=5.0, max_coordinates=50, request=fetch_json):
        if not network_version or not profile.isascii() or not profile.isalpha():
            raise ValueError("graph version and profile are required")
        if not (0 < snap_meters < float("inf") and 0 < timeout < float("inf")
                and 2 <= max_coordinates <= 100):
            raise ValueError("invalid OSRM request limits")
        self.base_url = base_url.rstrip("/")
        self.network_version = network_version
        self.profile = profile
        self.snap_meters = snap_meters
        self.timeout = timeout
        self.max_coordinates = max_coordinates
        self.request = request

    def _get(self, operation, coordinates, **options):
        path = ";".join(f"{x:.8f},{y:.8f}" for x, y in coordinates)
        url = f"{self.base_url}/{operation}/v1/{self.profile}/{path}?{urlencode(options)}"
        try:
            result = self.request(url, self.timeout)
            code = result["code"]
        except (OSError, ValueError, TypeError, KeyError) as error:
            raise ProviderFailure("unavailable", "OSRM_TRANSPORT") from error
        if code == "Ok":
            return result
        if code == "NoSegment":
            raise ProviderFailure("out_of_coverage", "SNAP_NOT_FOUND")
        if code == "NoRoute" and operation == "route":
            raise ProviderFailure("no_route", "DISCONNECTED")
        raise ProviderFailure("unavailable", f"OSRM_{code}" if code in (
            "NoTable", "TooBig", "InvalidQuery", "InvalidValue", "NotImplemented"
        ) else "OSRM_RESPONSE")

    def snap(self, point: Point) -> Snap:
        response = self._get("nearest", [point.coordinates], number=1, generate_hints="true")
        try:
            waypoint = response["waypoints"][0]
            distance = waypoint["distance"]
            coordinate = tuple(waypoint["location"])
            Point(coordinate[1], coordinate[0], point.coordinate_version)
            hint = waypoint["hint"]
            if (len(coordinate) != 2 or not isinstance(hint, str) or not hint
                    or not isfinite(distance) or distance < 0):
                raise ValueError("invalid waypoint")
        except (KeyError, IndexError, ValueError, TypeError) as error:
            raise ProviderFailure("unavailable", "OSRM_BAD_SNAP") from error
        if distance > self.snap_meters:
            raise ProviderFailure("out_of_coverage", "SNAP_TOO_FAR")
        return Snap(point.coordinates, coordinate, hint)

    def _pinned(self, operation, snaps, **options):
        return self._get(operation, [snap.input_coordinate for snap in snaps],
                         hints=";".join(snap.hint for snap in snaps), **options)

    def table(self, snaps, sources, destinations):
        return self._pinned("table", snaps, sources=";".join(map(str, sources)),
                            destinations=";".join(map(str, destinations)),
                            annotations="duration,distance")

    def route(self, source: Snap, destination: Snap):
        return self._pinned("route", [source, destination], overview="full", geometries="geojson",
                            alternatives="false", steps="false")
