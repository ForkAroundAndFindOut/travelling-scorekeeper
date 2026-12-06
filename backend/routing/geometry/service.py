"""Selected-leg geometry, withheld when directed Route and Table disagree."""

from dataclasses import dataclass

from backend.routing.matrix.models import Estimate, Point, Status, TravelPair
from backend.routing.providers.osrm import ProviderFailure, quantity

GEOMETRY_VERSION = "osrm-geojson-v1"
SECONDS_TOLERANCE = 1
METERS_TOLERANCE = 1


@dataclass(frozen=True)
class LegGeometry:
    estimate: Estimate
    status: Status
    geojson: dict | None
    geometry_version: str = GEOMETRY_VERSION
    reason: str | None = None


def geometry(estimator, points, network_version):
    pairs = [TravelPair(a, b) for a, b in zip(points, points[1:])]
    return tuple(geometry_for_estimate(estimator.provider, estimate)
                 for estimate in estimator.estimate(pairs, network_version))


def geometry_for_estimate(provider, estimate):
    if estimate.status != "ok":
        return LegGeometry(estimate, estimate.status, None, reason=estimate.reason)
    if estimate.source == "same_location":
        return LegGeometry(estimate, "ok", None)
    if estimate.network_version != provider.network_version or estimate.snaps is None:
        return LegGeometry(estimate, "unavailable", None, reason="PINNED_SNAP_UNAVAILABLE")
    try:
        response = provider.route(*estimate.snaps)
        route = response["routes"][0]
        shape = route["geometry"]
        coordinates = [tuple(coordinate) for coordinate in shape["coordinates"]]
        if shape["type"] != "LineString" or len(coordinates) < 2:
            raise ValueError("invalid line")
        for x, y in coordinates:
            Point(y, x, "geometry")
        waypoints = response["waypoints"]
        if (len(waypoints) != 2 or any(
            tuple(waypoint["location"]) != snap.coordinate
            for waypoint, snap in zip(waypoints, estimate.snaps)
        ) or (coordinates[0], coordinates[-1]) != tuple(snap.coordinate for snap in estimate.snaps)):
            return LegGeometry(estimate, "unavailable", None, reason="SNAP_MISMATCH")
        if (abs(quantity(route["duration"]) - estimate.base_seconds) > SECONDS_TOLERANCE
                or abs(quantity(route["distance"]) - estimate.base_meters) > METERS_TOLERANCE):
            return LegGeometry(estimate, "unavailable", None, reason="TABLE_ROUTE_MISMATCH")
    except ProviderFailure as error:
        reason = error.reason if error.status == "unavailable" else "TABLE_ROUTE_MISMATCH"
        return LegGeometry(estimate, "unavailable", None, reason=reason)
    except (KeyError, IndexError, ValueError, TypeError):
        return LegGeometry(estimate, "unavailable", None, reason="OSRM_BAD_GEOMETRY")
    return LegGeometry(estimate, "ok", {"type": "LineString", "coordinates": coordinates})
