import type { Feature, LineString, MultiLineString } from "geojson"
import type { RoadGeometryRequest, W4GeometryLeg } from "../map/routeOverlay"

export type Point = { latitude: number; longitude: number }
export type Bounds = [west: number, south: number, east: number, north: number]
export type AssignmentRef = { eventId: string; sessionId?: string | null }
export type Selection = "required" | "preferred" | "excluded" | "final"

export type Origin = {
  name: string
  point: Point
  timeZone: string
  source: "manual" | "map_pin" | "geocoded" | "device"
}
export type NamedOrigin = Origin & {
  id: string
  createdAt: string
  retentionRef: string
  attribution: string | null
  attributionUrl: string | null
}
export type LookupCandidate = {
  label: string
  locality: string | null
  point: Point
  timeZones: string[]
}
export type LookupResults = {
  status: "ok" | "unavailable"
  candidates: LookupCandidate[]
  attribution: string | null
  attributionUrl: string | null
  canSave: boolean
}
export type Availability = { fromUtc: string; untilUtc: string }
export type Filters = {
  localDateFrom?: string
  localDateThrough?: string
  sportId?: string
  /** Legacy single-league filter used by existing discovery clients. */
  leagueId?: string
  leagueIds?: string[]
  teamId?: string
}
export type TravelPolicy = {
  maxDailyDriveHours: number
  minimumRestHours: number
  contingencyMinutes: number
}
export type PlanLaunch = {
  origin: { id: string | null; coordinateVersion: number | null; point: Point }
  originTimeZone: string
  availability: Availability
  planningTimeZone: string
  filters: Filters
  policy: Pick<TravelPolicy, "maxDailyDriveHours" | "minimumRestHours"> & { contingencyFloorSeconds: number }
}
export type LookupOption = { id: string; label: string }
export type FilterOptions = { sports: LookupOption[]; leagues: LookupOption[]; teams: LookupOption[] }

export type Parking = {
  status: "free" | "conditional_free" | "credential_required" | "paid" | "unknown"
  restrictions: string | null
  sourceUrl: string | null
  verifiedAt: string | null
}
export type Venue = {
  id: string
  name: string
  locality: string | null
  address: string | null
  point: Point | null
  entrance: Point | null
  timeZone: string | null
  coordinateVersion: number | null
  websiteUrl: string | null
  teamIds: string[]
  parking: Parking | null
  attribution: string
}
export type Event = {
  planningAvailable?: boolean
  id: string
  name: string
  sportId: string
  leagueId: string
  teamIds: string[]
  venueId: string | null
  locationLabel: string | null
  venueTimeZone: string | null
  localDate: string | null
  startUtc: string | null
  timeConfidence: "confirmed" | "tentative" | "tbd"
  status: string
  neutral: boolean | null
  conditional: boolean
  attribution: string
}
export type EventRow = { event: Event; venue: Venue | null; distanceMeters: number | null }
export type MapVenue = { venue: Venue; distanceMeters: number | null; eventCount: number; eventIds?: string[] }
export type VenueDetail = { venue: Venue; events: Event[] }
export type Coverage = {
  leagueId: string
  seasonId: string
  phase: string
  fromDate: string
  throughDate: string
  asOf: string
  access: string
  publication: "complete" | "partial" | "unpublished" | "unknown"
  freshness: "current" | "stale" | "unknown"
  publishedCount: number | null
  matchedCount: number | null
  missingCount: number | null
  extraCount: number | null
  venueIdCount: number | null
  pointCount: number | null
  confirmedStartCount: number | null
  reference: string | null
  verifiedAt: string | null
  lastGoodAt: string | null
  verifiedEmptyImport: boolean
}
export type RoadCoverage = { status: string; networkVersion: string | null; description: string }
export type DiscoveryResult = {
  catalogVersion: string
  totalEvents: number
  totalVenues: number
  totalUnlocated: number
  mapVenues: MapVenue[]
  events: EventRow[]
  unlocated: EventRow[]
  nextCursor: string | null
  coverage: Coverage[]
  roadCoverage: RoadCoverage
}
export type DataHealth = {
  catalogVersion: string
  coverage: Coverage[]
  roadCoverage: RoadCoverage
  unknownDateEvents: EventRow[]
  unresolvedEvents: EventRow[]
}
export type BookmarkInput = { venueId: string; eventId?: string | null; notes?: string }
export type Bookmark = Required<BookmarkInput> & { id: string; createdAt: string }
export type SearchInput = {
  radiusMiles?: number
  includeUnlocated?: boolean
  filters: Filters
  availability: Availability | null
  origin: Point | null
  bbox: Bounds | null
}
export type RouteStop = { ref: AssignmentRef; name: string; point: Point | null; final?: boolean }
export type RouteOverlay = {
  resultId: string
  origin?: Point
  networkVersion: string
  stops: RouteStop[]
  legs: {
    name: string
    networkVersion: string | null
    geometry: Feature<LineString | MultiLineString> | null
  }[]
}

export interface DiscoveryClient {
  search(input: SearchInput, cursor: string | null, signal: AbortSignal): Promise<DiscoveryResult>
  event(id: string, signal: AbortSignal): Promise<EventRow>
  venue(id: string, input: SearchInput, signal: AbortSignal): Promise<VenueDetail>
  dataHealth(signal: AbortSignal): Promise<DataHealth>
  searchOrigins(query: string, signal: AbortSignal): Promise<LookupResults>
  resolveZones(point: Point, signal: AbortSignal): Promise<string[]>
  origins(signal: AbortSignal): Promise<NamedOrigin[]>
  saveOrigin(origin: Origin): Promise<NamedOrigin>
  deleteOrigin(id: string): Promise<void>
  pins(signal: AbortSignal): Promise<Bookmark[]>
  savePin(input: BookmarkInput): Promise<Bookmark>
  deletePin(id: string): Promise<void>
  routeGeometry?(input: RoadGeometryRequest, signal: AbortSignal): Promise<{ legs: W4GeometryLeg[] }>
}
