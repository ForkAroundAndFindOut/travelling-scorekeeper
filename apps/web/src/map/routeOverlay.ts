import type { FeatureCollection, LineString, MultiLineString } from "geojson"
import type { Point, RouteOverlay } from "../discovery/types"

type RoutePoint = { id: string | null; point: Point; coordinateVersion: number | null }
type Pair = { origin: RoutePoint; destination: RoutePoint; mode?: "drive" }
type Estimate = {
  pair: Pair
  networkVersion: string
  status: string
  durationSeconds: number | null
  distanceMeters: number | null
}
export type W4GeometryLeg = { estimate: Estimate; status: string; geojson: LineString | null }
export type SelectedRoute = Omit<RouteOverlay, "legs"> & { legs: { name: string; estimate: Estimate }[] }
export type RoadGeometryRequest = { networkVersion: string; pairs: Pair[] }

function sameEndpoint(first: RoutePoint, second: RoutePoint) {
  return first.id === second.id && first.coordinateVersion === second.coordinateVersion &&
    first.point.longitude === second.point.longitude && first.point.latitude === second.point.latitude
}

export function routeOverlayFromW4(route: SelectedRoute, response: { legs: W4GeometryLeg[] } | null): RouteOverlay {
  return {
    ...route,
    legs: route.legs.map(({ name, estimate }, index) => {
      const line = response?.legs[index]
      const reported = line?.estimate
      const geometry = line?.status === "ok" && line.geojson && reported?.status === "ok" &&
        estimate.status === "ok" && estimate.networkVersion === route.networkVersion &&
        reported.networkVersion === route.networkVersion &&
        reported.durationSeconds === estimate.durationSeconds && reported.distanceMeters === estimate.distanceMeters &&
        sameEndpoint(reported.pair.origin, estimate.pair.origin) &&
        sameEndpoint(reported.pair.destination, estimate.pair.destination)
        ? { type: "Feature" as const, geometry: line.geojson, properties: {} } : null
      return { name, geometry, networkVersion: reported?.networkVersion ?? null }
    }),
  }
}

export function verifiedGeometry(route: RouteOverlay | undefined): FeatureCollection<LineString | MultiLineString> {
  return {
    type: "FeatureCollection",
    features: route?.legs.flatMap(leg =>
      leg.geometry && leg.networkVersion === route.networkVersion ? [leg.geometry] : [],
    ) ?? [],
  }
}
