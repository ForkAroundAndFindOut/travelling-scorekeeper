import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import type { StyleSpecification } from "maplibre-gl"
import { RouteBuilder } from "../route-builder/RouteBuilder"
import { useRouteBuilder, type BuilderLaunch, type BuilderStop } from "../route-builder/useRouteBuilder"
import { referenceKey } from "../itinerary/api"
import { DiscoveryMap } from "../map/DiscoveryMap"
import { routeOverlayFromW4, type SelectedRoute, type W4GeometryLeg } from "../map/routeOverlay"
import { SavedPins, usePins } from "../pins/SavedPins"
import { CoveragePanel, DataHealthPanel } from "./CoveragePanel"
import { Details, venueTime, type DetailTarget } from "./Details"
import { DiscoverySettings } from "./DiscoverySettings"
import { OriginPicker } from "./OriginPicker"
import { calendarAvailability, intersectAvailability } from "./time"
import { useDiscovery } from "./useDiscovery"
import type {
  AssignmentRef, Availability, Bounds, DiscoveryClient, FilterOptions, Filters,
  Origin, PlanLaunch, Point, RouteOverlay, SearchInput, Selection, TravelPolicy,
} from "./types"
import "./workspace.css"

export type ExpenseTarget = {
  resultId: string
  assignmentRef: AssignmentRef
  expenseLineId: string
  draftId?: string
  draftVersion?: number
}

export type DiscoveryWorkspaceProps = {
  client: DiscoveryClient
  filterOptions: FilterOptions
  initialOrigin?: Origin
  initialAvailability?: Availability
  initialFilters?: Filters
  initialPolicy?: TravelPolicy
  mode?: "discovery" | "compare" | "my-routes"
  selections?: Readonly<Record<string, Selection>>
  routeOverlay?: RouteOverlay
  selectedRoute?: SelectedRoute
  mapStyle?: StyleSpecification
  mapAttribution?: { title: string; url: string }
  onSelection?: (ref: AssignmentRef, selection: Selection) => void
  onAddToRoute?: (ref: AssignmentRef) => void
  onParkingEstimate?: (ref: AssignmentRef) => void
  onWorkStatus?: (ref: AssignmentRef, label: string) => void
  onExploreRoutes?: (input: PlanLaunch, stops: BuilderStop[]) => void
  onReviewBuilder?: (input: PlanLaunch, stops: BuilderStop[]) => void
  onEditExpense?: (target: ExpenseTarget) => void
  renderPlanning?: (controls: {
    launchInput: PlanLaunch | null
    stops: BuilderStop[]
    openExpense?: (target: ExpenseTarget) => void
    openEvent: (ref: AssignmentRef) => void
    focusMap: () => void
  }) => ReactNode
}

const emptyVenues: [] = []
const ignoreBounds = () => {}
const defaultPolicy: TravelPolicy = { maxDailyDriveHours: 12, minimumRestHours: 8, contingencyMinutes: 15 }
const steps = [
  { id: "starting-point", label: "Starting point" },
  { id: "leagues-and-dates", label: "Leagues & dates" },
  { id: "find-games", label: "Find games" },
  { id: "current-route", label: "Manage route" },
] as const
type Step = typeof steps[number]["id"]
type SearchArea = "all" | "map" | "radius"

export function DiscoveryWorkspace(props: DiscoveryWorkspaceProps) {
  const { client, filterOptions, mode = "discovery" } = props
  const [origin, setOrigin] = useState<Origin | null>(props.initialOrigin ?? null)
  const [mapPoint, setMapPoint] = useState<Point | null>(null)
  const [picking, setPicking] = useState(false)
  const [bbox, setBbox] = useState<Bounds | null>(null)
  const [availability, setAvailability] = useState<Availability | null>(props.initialAvailability ?? null)
  const [validWindow, setValidWindow] = useState(true)
  const [windowReset, setWindowReset] = useState(0)
  const [step, setStep] = useState<Step>("starting-point")
  const [resultView, setResultView] = useState<"list" | "map">("map")
  const [showAllGames, setShowAllGames] = useState(false)
  const [hideUnresolved, setHideUnresolved] = useState(true)
  const [qaArea, setQaArea] = useState<SearchArea>("all")
  const [radius, setRadius] = useState("100")
  const [mapUnavailable, setMapUnavailable] = useState(false)
  const [planningSettingsOpen, setPlanningSettingsOpen] = useState(false)
  const [filters, setFilters] = useState<Filters>(props.initialFilters ?? {})
  const [policy, setPolicy] = useState<TravelPolicy>(props.initialPolicy ?? defaultPolicy)
  const [detail, setDetail] = useState<DetailTarget>()
  const [selectionVenues, setSelectionVenues] = useState<Record<string, string>>({})
  const [routeResponse, setRouteResponse] = useState<{ route: SelectedRoute; legs: W4GeometryLeg[] }>()
  const focusReturn = useRef<HTMLElement | null>(null)
  const workspace = useRef<HTMLElement>(null)
  const mapRegion = useRef<HTMLElement>(null)
  const bookmarks = usePins(client)
  const zone = origin?.timeZone ?? "UTC"
  const discovery = mode === "discovery"
  const localDatesValid = (!filters.localDateFrom && !filters.localDateThrough) || Boolean(
    filters.localDateFrom && filters.localDateThrough && filters.localDateFrom <= filters.localDateThrough,
  )
  const dateWindow = useMemo(() => calendarAvailability(filters.localDateFrom, filters.localDateThrough, zone),
    [filters.localDateFrom, filters.localDateThrough, zone])
  const searchWindow = useMemo(() => {
    if (!availability || !dateWindow) return availability ?? dateWindow
    return intersectAvailability(availability, dateWindow)
  }, [availability, dateWindow])
  const disjoint = Boolean(availability && dateWindow && !searchWindow)
  const area = showAllGames ? qaArea : "map"
  const searchBounds = area === "map" ? bbox : null
  const radiusMiles = area === "radius" ? Number(radius) : undefined
  const discoveryWindow = showAllGames ? dateWindow : searchWindow
  const query = useMemo<SearchInput>(() => ({
    filters,
    availability: discoveryWindow,
    origin: origin?.point ?? null,
    bbox: searchBounds,
    radiusMiles,
    includeUnlocated: !hideUnresolved,
  }), [filters, discoveryWindow, origin?.point, searchBounds, radiusMiles, hideUnresolved])
  const datesReady = localDatesValid && (showAllGames || !disjoint)
  const radiusReady = radiusMiles === undefined || Boolean(origin && Number.isFinite(radiusMiles) && radiusMiles > 0)
  const areaReady = area !== "map" || bbox !== null || mapUnavailable
  const canSearch = datesReady && radiusReady && areaReady
  const search = useDiscovery(client, query, discovery && step === "find-games" && canSearch)
  const { result } = search
  const resultCount = result ? result.totalEvents + result.totalUnlocated : 0
  const routeWindow = availability ?? dateWindow
  const builderLaunch: BuilderLaunch | null = routeWindow && validWindow
    ? {
        origin: origin ? { id: null, coordinateVersion: null, point: origin.point } : null,
        originTimeZone: zone, availability: routeWindow, planningTimeZone: zone,
        gameDates: !availability && filters.localDateFrom && filters.localDateThrough
          ? [filters.localDateFrom, filters.localDateThrough] : undefined,
        filters,
        policy: {
          maxDailyDriveHours: policy.maxDailyDriveHours, minimumRestHours: policy.minimumRestHours,
          contingencyFloorSeconds: policy.contingencyMinutes * 60,
        },
      } : null
  const builder = useRouteBuilder(builderLaunch, origin?.name)
  const launchInput = builder.homeLaunch
  const routeEvents = new Set(builder.stops.map(stop => stop.ref.eventId))
  const leagueLabel = (id: string) => filterOptions.leagues.find(league => league.id === id)?.label ?? id
  const selectedRoute = mode === "compare" ? props.selectedRoute : undefined
  const overlay = useMemo(() => selectedRoute
    ? routeOverlayFromW4(selectedRoute, routeResponse?.route === selectedRoute ? routeResponse : null)
    : props.routeOverlay, [selectedRoute, routeResponse, props.routeOverlay])

  useEffect(() => {
    if (!selectedRoute || selectedRoute.legs.length === 0 || !client.routeGeometry) return
    const controller = new AbortController()
    client.routeGeometry({
      networkVersion: selectedRoute.networkVersion,
      pairs: selectedRoute.legs.map(leg => leg.estimate.pair),
    }, controller.signal).then(response => {
      if (!controller.signal.aborted) setRouteResponse({ route: selectedRoute, legs: response.legs })
    }, () => {
      if (!controller.signal.aborted) setRouteResponse({ route: selectedRoute, legs: [] })
    })
    return () => controller.abort()
  }, [client, selectedRoute])

  useEffect(() => {
    const controller = new AbortController()
    const ids = Object.keys(props.selections ?? {})
    if (ids.length === 0) return
    Promise.allSettled(ids.map(id => client.event(id, controller.signal))).then(rows => {
      if (controller.signal.aborted) return
      const pairs: [string, string][] = []
      for (const row of rows) {
        if (row.status === "fulfilled" && row.value.event.venueId) {
          pairs.push([row.value.event.id, row.value.event.venueId])
        }
      }
      setSelectionVenues(Object.fromEntries(pairs))
    })
    return () => controller.abort()
  }, [client, props.selections])

  const updateBounds = useCallback((bounds: Bounds) => {
    setMapUnavailable(false)
    setBbox(previous => previous?.every((value, index) => Math.abs(value - bounds[index]) < 0.000001) ? previous : bounds)
  }, [])

  function changeOrigin(value: Origin) {
    if (value.timeZone !== zone) setValidWindow(true)
    if (value.point.latitude !== origin?.point.latitude || value.point.longitude !== origin?.point.longitude) {
      setBbox(null)
      if (area === "map" && !mapUnavailable) setResultView("map")
    }
    setOrigin(value)
    setPicking(false)
  }

  function changeWindow(window: Availability | null) {
    setValidWindow(window !== null)
    if (window) setAvailability(window)
  }

  function jumpToStep(next: Step) {
    setStep(next)
    if (next !== "starting-point") setPicking(false)
    window.requestAnimationFrame(() => {
      const target = document.getElementById(next)
      target?.focus({ preventScroll: true })
      target?.scrollIntoView({ block: "start" })
    })
  }

  function openDetail(target: DetailTarget) {
    if (!detail) focusReturn.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    setDetail(target)
  }

  function closeDetail() {
    setDetail(undefined)
    window.requestAnimationFrame(() => {
      const trigger = focusReturn.current
      if (trigger?.isConnected && trigger.getClientRects().length) trigger.focus()
      else workspace.current?.focus()
    })
  }

  const marks: Record<string, string> = {}
  const venueMarks = new Map<string, Set<string>>()
  function mark(venueId: string, status: string) {
    const statuses = venueMarks.get(venueId) ?? new Set()
    statuses.add(status)
    venueMarks.set(venueId, statuses)
  }
  for (const bookmark of bookmarks.pins) mark(bookmark.venueId, "Saved")
  for (const [eventId, venueId] of Object.entries(selectionVenues)) {
    const status = props.selections?.[eventId]
    if (status) mark(venueId, status)
  }
  for (const row of result?.mapVenues ?? []) {
    for (const eventId of row.eventIds ?? []) {
      const status = props.selections?.[eventId]
      if (status) mark(row.venue.id, status)
      if (routeEvents.has(eventId)) mark(row.venue.id, "On route")
    }
  }
  for (const [venueId, statuses] of venueMarks) marks[venueId] = [...statuses].join(" · ")

  return <section className={discovery ? "w3-workspace w3-workspace--builder" : "w3-workspace"}
    aria-label="Sports travel workspace" tabIndex={-1} ref={workspace}>
    <header className="w3-workspace-header">
      <div>
        <h1>{discovery ? "Build your route" : mode === "compare" ? "Compare routes" : "My routes"}</h1>
        {!discovery && <p>{origin?.name ?? "Choose a starting point"} · {zone}</p>}
      </div>
      {props.onExploreRoutes && discovery && <button type="button" disabled={!launchInput || !canSearch}
        onClick={() => { if (launchInput) props.onExploreRoutes!(launchInput, builder.stops) }}>Explore route options</button>}
    </header>
    {discovery && <nav className="w3-section-nav" aria-label="Discover steps">
      {steps.map(({ id, label }) => <button key={id} type="button"
        aria-current={id === step ? "step" : undefined} onClick={() => jumpToStep(id)}>{label}</button>)}
    </nav>}
    {!discovery && <div className="w3-planning-controls">
      <button type="button" aria-controls="discovery-setup" aria-expanded={planningSettingsOpen}
        onClick={() => setPlanningSettingsOpen(open => !open)}>Search settings</button>
    </div>}
    <div className={discovery ? "w3-discovery-layout" : "w3-planning-layout"} data-step={step}>
      <div className="w3-guided" hidden={discovery && step === "current-route"}>
        <div className="w3-setup" id="discovery-setup" hidden={!discovery && !planningSettingsOpen}>
          <section id="starting-point" className="w3-step-panel" tabIndex={-1}
            aria-labelledby="starting-point-title" hidden={discovery && step !== "starting-point"}>
            <h2 id="starting-point-title">Starting point</h2>
            <OriginPicker client={client} value={origin} onChange={changeOrigin} mapPoint={mapPoint}
              picking={picking} canPick={mode !== "my-routes"} onPick={() => setPicking(value => !value)} />
            {picking && <DiscoveryMap home={origin} venues={emptyVenues} marks={marks} onViewport={ignoreBounds}
              onVenue={() => {}} onPick={point => { setMapPoint(point); setPicking(false) }}
              style={props.mapStyle} attribution={props.mapAttribution} />}
            {discovery && <button type="button" className="w3-next"
              onClick={() => jumpToStep("leagues-and-dates")}>Continue to leagues &amp; dates</button>}
          </section>
          <section id="leagues-and-dates" className="w3-step-panel" tabIndex={-1}
            aria-labelledby="leagues-and-dates-title" hidden={discovery && step !== "leagues-and-dates"}>
            <h2 id="leagues-and-dates-title">Leagues &amp; dates</h2>
            <DiscoverySettings filterOptions={filterOptions} filters={filters}
              onFilters={changes => setFilters(current => ({ ...current, ...changes }))}
              zone={zone} datesValid={localDatesValid} availability={availability} dateWindow={dateWindow}
              windowValid={validWindow} windowReset={windowReset} onWindow={changeWindow}
              onResetWindow={() => { setAvailability(null); setValidWindow(true); setWindowReset(value => value + 1) }}
              policy={policy} onPolicy={changes => setPolicy(current => ({ ...current, ...changes }))} />
            {discovery && <button type="button" className="w3-primary w3-next" disabled={!datesReady}
              onClick={() => jumpToStep("find-games")}>Show games</button>}
          </section>
        </div>
      {mode === "compare" && <DiscoveryMap home={origin} venues={emptyVenues}
        marks={marks} onViewport={ignoreBounds} onVenue={id => openDetail({ kind: "venue", id })}
        style={props.mapStyle} attribution={props.mapAttribution} route={overlay} regionRef={mapRegion} />}
      {discovery && <section id="find-games" tabIndex={-1} aria-label="Events in this area" className="w3-events"
        hidden={step !== "find-games"}>
        <header className="w3-results-heading">
          <h2>Find games</h2>
          {result && canSearch && <p role="status" className="rb-count">
            {resultCount} {resultCount === 1 ? "game" : "games"}
          </p>}
        </header>
        <div className="w3-result-controls">
          <div className="w3-view-toggle" role="group" aria-label="Results view">
            <button type="button" aria-pressed={resultView === "list"} onClick={() => setResultView("list")}>List</button>
            <button type="button" aria-pressed={resultView === "map"} onClick={() => setResultView("map")}>Map</button>
          </div>
          <label>
            <input type="checkbox" checked={showAllGames} onChange={event => setShowAllGames(event.target.checked)} />
            Show all games (QA)
          </label>
          <label>
            <input type="checkbox" checked={hideUnresolved} onChange={event => setHideUnresolved(event.target.checked)} />
            Hide location unresolved games
          </label>
        </div>
        {showAllGames && <fieldset>
          <legend>QA search area</legend>
          <div className="w3-form-grid">
            <label>Search area<select value={qaArea} onChange={event => {
              const next = event.target.value as SearchArea
              setQaArea(next)
              if (next === "map" && !bbox && !mapUnavailable) setResultView("map")
            }}>
              <option value="all">All locations</option>
              <option value="map">Current map area</option>
              <option value="radius">Within distance of starting point</option>
            </select></label>
            {area === "radius" && <label>Maximum distance (miles, straight-line)
              <input type="number" min="0" step="any" value={radius} onChange={event => setRadius(event.target.value)} />
            </label>}
          </div>
          {area === "radius" && !origin && <button type="button" onClick={() => jumpToStep("starting-point")}>
            Set a starting point
          </button>}
          {area === "radius" && origin && !radiusReady && <p role="alert">Enter a distance greater than zero.</p>}
        </fieldset>}
        {area === "map" && resultView === "list" && areaReady &&
          <p className="w3-muted">{mapUnavailable ? "Map unavailable. Showing all matching locations." : "Showing games in the current map area."}</p>}
        {area === "map" && !areaReady && resultView === "list" && <p>Open Map to set the search area.</p>}
        {!datesReady && <p role="alert">{localDatesValid
          ? "Your exact availability falls outside the game dates."
          : "Set both game dates in Leagues & dates."}</p>}
        {(canSearch || (datesReady && resultView === "map" && !areaReady)) && !result && !search.error && <p role="status">Finding games…</p>}
        {canSearch && search.error && <p role="alert">{search.error} <button type="button" onClick={search.refresh}>Retry</button></p>}
        {(bbox || (step === "find-games" && resultView === "map")) && <div hidden={resultView !== "map" || !datesReady}>
          <DiscoveryMap home={origin} venues={result?.mapVenues ?? emptyVenues}
            marks={marks} onViewport={updateBounds} onUnavailable={() => setMapUnavailable(true)}
            onVenue={id => openDetail({ kind: "venue", id })}
            style={props.mapStyle} attribution={props.mapAttribution} />
        </div>}
        {canSearch && result && <div aria-busy={search.loading}>
          <section aria-label="Game list">
          {result.events.length === 0 && !search.loading && <p>No located events match this view.</p>}
          <ol className="w3-rows">{result.events.map(({ event, venue, distanceMeters }) => {
            const ref = { eventId: event.id }
            const added = builder.stops.some(stop => referenceKey(stop.ref) === referenceKey(ref))
            return <li className="w3-game-row" key={event.id}>
              <p className="w3-game-time">{venueTime(event)}</p>
              <div className="w3-game-facts">
                <h3><button type="button" className="w3-event-link"
                  onClick={() => openDetail({ kind: "event", id: event.id })}>{event.name}</button></h3>
                {venue?.name && <p>{venue.name}</p>}
                {distanceMeters !== null && <small>{(distanceMeters / 1609.344).toFixed(1)} mi straight-line from origin</small>}
                {props.selections?.[event.id] && <p><small>Selection · {props.selections[event.id]}</small></p>}
                {bookmarks.pins.some(pin => pin.eventId === event.id) && <p><small>Saved event</small></p>}
              </div>
              <button type="button" className="w3-primary w3-add-game" disabled={added}
                onClick={() => builder.add(ref, event.name, [venue?.name, venueTime(event)].filter(Boolean).join(" · "))}>
                {added ? "Added to route" : "Add to route"}
              </button>
            </li>
          })}</ol>
          </section>
          {!hideUnresolved && result.totalUnlocated > 0 && <section className="w3-unlocated">
            <h3>Location unresolved · {result.totalUnlocated}</h3>
            <p>These games match the league and date filters. They have no map pin or measured distance.</p>
            <ul className="w3-plain">{result.unlocated.map(({ event }) => <li key={event.id}>
              <button type="button" className="w3-event-link"
                onClick={() => openDetail({ kind: "event", id: event.id })}>{event.name}</button>
              <p>{event.locationLabel ?? "Venue unresolved"} · {venueTime(event)}</p>
              <p>Location unverified · drive time may be unavailable</p>
              <button type="button" className="w3-primary"
                disabled={builder.stops.some(stop => referenceKey(stop.ref) === referenceKey({ eventId: event.id }))}
                onClick={() => builder.add({ eventId: event.id }, event.name, `Location unverified · ${venueTime(event)}`)}>
                {builder.stops.some(stop => referenceKey(stop.ref) === referenceKey({ eventId: event.id })) ? "Added to route" : "Add to route"}
              </button>
            </li>)}</ul>
          </section>}
          {result.nextCursor && <button type="button" disabled={search.loading}
            onClick={() => void search.loadMore()}>Load more</button>}
        </div>}
      </section>}
      {!discovery && props.renderPlanning?.({
        launchInput: canSearch ? launchInput : null, stops: builder.stops, openExpense: props.onEditExpense,
        openEvent: ref => openDetail({ kind: "event", id: ref.eventId }),
        focusMap: () => {
          mapRegion.current?.focus({ preventScroll: true })
          mapRegion.current?.scrollIntoView({ block: "start" })
        },
      })}
      </div>
      {discovery && <div className="w3-route-side">
        <RouteBuilder state={builder} launch={builderLaunch} origin={origin} mapStyle={props.mapStyle}
          mapAttribution={props.mapAttribution} showReport={step === "current-route"} onBuild={() => {
            jumpToStep("current-route")
            builder.build()
          }} onReview={() => {
          if (builder.reviewLaunch) props.onReviewBuilder?.(builder.reviewLaunch, builder.stops)
        }} />
      </div>}
    </div>
    <div className="w3-workspace-resources">
      <SavedPins pins={bookmarks.pins} open={openDetail} disabled={bookmarks.disabled} error={bookmarks.error} />
      {discovery && <>
      {result && <details className="w3-control-panel">
        <summary>Schedule and road coverage</summary>
        <CoveragePanel rows={result.coverage} roads={result.roadCoverage} leagueLabel={leagueLabel} />
      </details>}
      <DataHealthPanel client={client} leagueLabel={leagueLabel}
        openEvent={id => openDetail({ kind: "event", id })} />
      </>}
    </div>
    {detail && <Details key={detail.kind + ":" + detail.id} target={detail} client={client} query={query}
      zone={zone} pins={bookmarks.pins} pinsDisabled={bookmarks.disabled} pinsError={bookmarks.error}
      togglePin={bookmarks.toggle} open={openDetail} close={closeDetail} onSelection={props.onSelection}
      onRoute={detail.kind === "event" && routeEvents.has(detail.id)}
      onStartTrip={discovery ? value => { changeOrigin(value); closeDetail(); jumpToStep("leagues-and-dates") } : undefined}
      onAddToRoute={(ref, label, detail) => { builder.add(ref, label, detail); closeDetail() }}
      onWorkStatus={(ref, label) => { closeDetail(); props.onWorkStatus?.(ref, label) }}
      onParkingEstimate={props.onParkingEstimate && (ref => { setDetail(undefined); props.onParkingEstimate!(ref) })}
      selection={props.selections?.[detail.id]} />}
  </section>
}
