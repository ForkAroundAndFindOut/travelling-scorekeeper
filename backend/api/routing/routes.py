"""Routing endpoints composed by the parent application."""

from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import Field

from contracts.v1.common import WireModel
from contracts.v1.planning import RoadEstimate, TravelEstimateBatch, TravelEstimateResponse, TravelPair

from backend.routing.geometry.service import GEOMETRY_VERSION
from backend.routing.matrix.models import Status
from backend.routing.matrix.service import TravelEstimator
from backend.routing.matrix.wire import read_pair, write_estimate


class GeometryRequest(TravelEstimateBatch):
    pairs: Annotated[list[TravelPair], Field(max_length=100)]


class GeoJsonLine(WireModel):
    type: Literal["LineString"]
    coordinates: list[tuple[float, float]]


class GeometryLeg(WireModel):
    estimate: RoadEstimate
    status: Status
    geometry_version: str = GEOMETRY_VERSION
    geojson: GeoJsonLine | None
    reason: str | None


class GeometryResponse(WireModel):
    legs: list[GeometryLeg]


def create_router(estimator: TravelEstimator, *, dependencies=()) -> APIRouter:
    router = APIRouter(dependencies=list(dependencies), tags=["routing"])

    @router.post("/routes/estimate", response_model=TravelEstimateResponse)
    def estimate(body: TravelEstimateBatch):
        edges = estimator.estimate(map(read_pair, body.pairs), body.network_version)
        return TravelEstimateResponse(estimates=[write_estimate(edge, pair) for edge, pair in zip(edges, body.pairs)])

    @router.post("/routes/geometry", response_model=GeometryResponse)
    def geometry(body: GeometryRequest):
        edges = estimator.estimate(map(read_pair, body.pairs), body.network_version)
        overlays, legs = {}, []
        for edge, pair in zip(edges, body.pairs):
            if edge.pair not in overlays:
                overlays[edge.pair] = estimator.geometry_for_estimate(edge)
            leg = overlays[edge.pair]
            legs.append(GeometryLeg(estimate=write_estimate(edge, pair), status=leg.status,
                                    geojson=leg.geojson, geometry_version=leg.geometry_version, reason=leg.reason))
        return GeometryResponse(legs=legs)

    return router
