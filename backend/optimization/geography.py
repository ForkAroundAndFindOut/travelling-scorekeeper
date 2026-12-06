"""Stable 50 km cells using the USGS contiguous-US Albers projection."""

from itertools import pairwise
from math import cos, floor, log, radians, sin, sqrt

from .models import Cell, Point


CELL_METERS = 50_000
_A = 6_378_137
_FLATTENING = 1 / 298.257222101
_ECC = sqrt(_FLATTENING * (2 - _FLATTENING))


def _q(phi: float) -> float:
    s = sin(phi)
    es = _ECC * s
    return (1 - _ECC**2) * (s / (1 - es**2) - log((1 - es) / (1 + es)) / (2 * _ECC))


def _m_squared(phi: float) -> float:
    return cos(phi)**2 / (1 - (_ECC * sin(phi))**2)


_PHI1, _PHI2 = radians(29.5), radians(45.5)
_N = (_m_squared(_PHI1) - _m_squared(_PHI2)) / (_q(_PHI2) - _q(_PHI1))
_C = _m_squared(_PHI1) + _N * _q(_PHI1)
_R0 = _A * sqrt(_C - _N * _q(radians(23))) / _N


def project(point: Point) -> tuple[float, float]:
    # At 50 km granularity the WGS84 coordinates are used directly with the USGS parameters.
    theta = _N * radians(point.longitude + 96)
    radius = _A * sqrt(_C - _N * _q(radians(point.latitude))) / _N
    return radius * sin(theta), _R0 - radius * cos(theta)


def cell(point: Point) -> Cell:
    x, y = project(point)
    return floor(x / CELL_METERS), floor(y / CELL_METERS)


def _grid_crossings(a: float, b: float) -> list[float]:
    return [(i * CELL_METERS - a) / (b - a)
            for i in range(floor(min(a, b) / CELL_METERS) + 1, floor(max(a, b) / CELL_METERS) + 1)]


def collapse_neighbors(values):
    result = []
    for value in values:
        if not result or result[-1] != value:
            result.append(value)
    return tuple(result)


def traversed(points: tuple[Point, ...]) -> tuple[Cell, ...]:
    if not points:
        return ()
    ordered = [cell(points[0])]
    for (ax, ay), (bx, by) in pairwise(map(project, points)):
        positions = sorted({0.0, 1.0, *_grid_crossings(ax, bx), *_grid_crossings(ay, by)})
        for before, after in pairwise(positions):
            progress = (before + after) / 2
            ordered.append((floor((ax + progress * (bx - ax)) / CELL_METERS),
                            floor((ay + progress * (by - ay)) / CELL_METERS)))
    ordered.append(cell(points[-1]))
    return collapse_neighbors(ordered)


def corridor_tier(point: Point, anchors: tuple[Point, ...]) -> int:
    """Order highway corridors heuristically. W5/W4 decide reachability."""
    x, y = project(point)
    projected = tuple(map(project, anchors))
    distances = []
    for (ax, ay), (bx, by) in pairwise(projected):
        dx, dy = bx - ax, by - ay
        denominator = dx * dx + dy * dy
        t = min(1, max(0, ((x - ax) * dx + (y - ay) * dy) / denominator)) if denominator else 0
        distances.append((x - ax - t * dx)**2 + (y - ay - t * dy)**2)
    distance = min(distances, default=(x - projected[0][0])**2 + (y - projected[0][1])**2)
    if distance <= CELL_METERS**2:
        return 0
    return 1 if distance <= (2 * CELL_METERS)**2 else 2
