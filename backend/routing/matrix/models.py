"""Directed, versioned road estimates shared by routing and planning."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Status = Literal["ok", "no_route", "out_of_coverage", "unavailable"]


@dataclass(frozen=True)
class Point:
    latitude: float
    longitude: float
    coordinate_version: str
    id: str | None = None

    def __post_init__(self):
        if not (-90 <= self.latitude <= 90 and -180 <= self.longitude <= 180):
            raise ValueError("point is outside WGS84 bounds")
        if not self.coordinate_version:
            raise ValueError("coordinate version is required")
        object.__setattr__(self, "latitude", float(self.latitude or 0))
        object.__setattr__(self, "longitude", float(self.longitude or 0))

    @property
    def coordinates(self) -> tuple[float, float]:
        return self.longitude, self.latitude


@dataclass(frozen=True)
class TravelPair:
    origin: Point
    destination: Point
    mode: Literal["drive"] = "drive"

    def __post_init__(self):
        if self.mode != "drive":
            raise ValueError("only drive estimates are supported")


@dataclass(frozen=True)
class Snap:
    input_coordinate: tuple[float, float]
    coordinate: tuple[float, float]
    hint: str


@dataclass(frozen=True)
class Estimate:
    pair: TravelPair
    status: Status
    base_seconds: int | None
    base_meters: int | None
    source: str
    calculated_at: datetime
    network_version: str
    reason: str | None = None
    snaps: tuple[Snap, Snap] | None = None
    expires_at: datetime | None = None

    def __post_init__(self):
        values = (self.base_seconds, self.base_meters)
        if self.status == "ok":
            if any(type(value) is not int or value < 0 for value in values):
                raise ValueError("successful estimates require nonnegative integer quantities")
        elif any(value is not None for value in values):
            raise ValueError("failed estimates cannot contain quantities")

    def is_current(self, at: datetime) -> bool:
        return self.expires_at is None or at < self.expires_at


@dataclass(frozen=True)
class Coverage:
    """Published service polygon in lon/lat. Boundary points are included."""

    ring: tuple[tuple[float, float], ...]

    def __post_init__(self):
        if len(self.ring) < 4 or self.ring[0] != self.ring[-1]:
            raise ValueError("coverage must be a closed polygon ring")
        if any(not (-180 <= x <= 180 and -90 <= y <= 90) for x, y in self.ring):
            raise ValueError("invalid coverage coordinate")

    def contains(self, point: Point) -> bool:
        x, y = point.coordinates
        inside = False
        for (x1, y1), (x2, y2) in zip(self.ring, self.ring[1:]):
            if (min(x1, x2) <= x <= max(x1, x2)
                    and min(y1, y2) <= y <= max(y1, y2)
                    and abs((x - x1) * (y2 - y1) - (y - y1) * (x2 - x1)) < 1e-12):
                return True
            if (y1 > y) != (y2 > y) and x < x1 + (x2 - x1) * (y - y1) / (y2 - y1):
                inside = not inside
        return inside
