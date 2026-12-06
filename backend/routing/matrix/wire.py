"""Translate only the W0 v1 routing boundary, retaining internal snap and expiry metadata."""

from contracts.v1.common import Point as WirePoint
from contracts.v1.planning import RoadEstimate, RoutePoint, TravelPair as WirePair

from backend.routing.matrix.models import Estimate, Point, TravelPair

UNVERSIONED = "unversioned"


def read_point(point: RoutePoint) -> Point:
    version = point.coordinate_version
    return Point(point.point.latitude, point.point.longitude,
                 str(version) if version is not None else UNVERSIONED, point.id)


def write_point(point: Point) -> RoutePoint:
    return RoutePoint(id=point.id, point=WirePoint(latitude=point.latitude, longitude=point.longitude),
                      coordinate_version=int(point.coordinate_version) if point.coordinate_version.isdecimal()
                      else None)


def read_pair(pair: WirePair) -> TravelPair:
    return TravelPair(read_point(pair.origin), read_point(pair.destination))


def write_estimate(edge: Estimate, pair: WirePair | None = None) -> RoadEstimate:
    return RoadEstimate(pair=pair or WirePair(origin=write_point(edge.pair.origin),
                                               destination=write_point(edge.pair.destination)),
                        status=edge.status, duration_seconds=edge.base_seconds, distance_meters=edge.base_meters,
                        source=edge.source, calculated_at=edge.calculated_at,
                        network_version=edge.network_version, reason=edge.reason)


def read_estimate(edge: RoadEstimate, *, expires_at=None) -> Estimate:
    return Estimate(read_pair(edge.pair), edge.status, edge.duration_seconds, edge.distance_meters,
                    edge.source, edge.calculated_at, edge.network_version, edge.reason, expires_at=expires_at)
