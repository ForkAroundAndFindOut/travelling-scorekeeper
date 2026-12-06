import { useCallback, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react"
import type { StyleSpecification } from "maplibre-gl"
import { DiscoveryMap } from "../map/DiscoveryMap"
import { routeOverlayFromW4, type SelectedRoute, type W4GeometryLeg } from "../map/routeOverlay"
import { SavedPins, usePins } from "../pins/SavedPins"
import { AvailabilityEditor } from "./AvailabilityEditor"
import { CoveragePanel, DataHealthPanel } from "./CoveragePanel"
import { Details, venueTime, type DetailTarget } from "./Details"
import { OriginPicker } from "./OriginPicker"
import { useDiscovery } from "./useDiscovery"
import type {
  AssignmentRef, Availability, Bounds, DiscoveryClient, FilterOptions, Filters, LookupOption,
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
  onExploreRoutes?: (input: PlanLaunch) => void
  onEditExpense?: (target: ExpenseTarget) => void
  renderPlanning?: (controls: {
    launchInput: PlanLaunch | null
    openExpense?: (target: ExpenseTarget) => void
    openEvent: (ref: AssignmentRef) => void
    focusMap: () => void
  }) => ReactNode
}

const emptyVenues: [] = []
const defaultPolicy: TravelPolicy = { maxDailyDriveHours: 12, minimumRestHours: 8, contingencyMinutes: 15 }

function FilterSelect({ label, options, value, onChange }: {
  label: string
  options: LookupOption[]
  value: string | undefined
  onChange: (value: string | undefined) => void
}) {
  const id = useId()
  return <div className="w3-filter-select">
    <label htmlFor={id}>{label}</label>
    <select id={id} value={value ?? ""} onChange={event => onChange(event.target.value || undefined)}>
      <option value="">All</option>
      {options.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
    </select>
  </div>
}

export function DiscoveryWorkspace(props: DiscoveryWorkspaceProps) {
  const { client, filterOptions, mode = "discovery" } = props
  const [origin, setOrigin] = useState<Origin | null>(props.initialOrigin ?? null)
  const [mapPoint, setMapPoint] = useState<Point | null>(null)
  const [picking, setPicking] = useState(false)
  const [bbox, setBbox] = useState<Bounds | null>(null)
  const [availability, setAvailability] = useState<Availability | null>(props.initialAvailability ?? null)
  const [validWindow, setValidWindow] = useState(Boolean(props.initialAvailability))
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
  const query = useMemo<SearchInput>(() => ({ filters, availability, origin: origin?.point ?? null, bbox }),
    [filters, availability, origin?.point, bbox])
  const search = useDiscovery(client, query, discovery && localDatesValid)
  const { result } = search
  const launchInput = origin && availability && validWindow && localDatesValid
    ? {
        origin: { id: null, coordinateVersion: null, point: origin.point },
        originTimeZone: zone, availability, planningTimeZone: zone, filters,
        policy: {
          maxDailyDriveHours: policy.maxDailyDriveHours, minimumRestHours: policy.minimumRestHours,
          contingencyFloorSeconds: policy.contingencyMinutes * 60,
        },
      } : null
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
    setBbox(previous => previous?.every((value, index) => Math.abs(value - bounds[index]) < 0.000001) ? previous : bounds)
  }, [])

  function changeOrigin(value: Origin) {
    if (value.timeZone !== zone) setValidWindow(Boolean(availability))
    setOrigin(value)
    setPicking(false)
  }

  function changeWindow(window: Availability | null) {
    setValidWindow(window !== null)
    if (window) setAvailability(window)
  }

  function changeFilter<K extends keyof Filters>(key: K, value: Filters[K]) {
    setFilters(current => ({ ...current, [key]: value }))
  }

  function openDetail(target: DetailTarget) {
    if (!detail) focusReturn.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    setDetail(target)
  }

  function closeDetail() {
    setDetail(undefined)
    window.requestAnimationFrame(() => {
      const trigger = focusReturn.current
      if (trigger?.isConnected) trigger.focus()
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
    }
  }
  for (const [venueId, statuses] of venueMarks) marks[venueId] = [...statuses].join(" · ")

  return <section className="w3-workspace" aria-label="Sports travel workspace" tabIndex={-1} ref={workspace}>
    <header className="w3-workspace-header">
      <div>
        <h1>{discovery ? "Discovery" : mode === "compare" ? "Compare routes" : "My routes"}</h1>
        <p>{origin?.name ?? "Choose a starting point"} · {zone}</p>
      </div>
      {props.onExploreRoutes && discovery && <button className="w3-primary" type="button" disabled={!launchInput}
        onClick={() => { if (launchInput) props.onExploreRoutes!(launchInput) }}>Explore route options</button>}
    </header>
    <div className="w3-setup">
      <OriginPicker client={client} value={origin} onChange={changeOrigin} mapPoint={mapPoint}
        picking={picking} canPick={mode !== "my-routes"} onPick={() => setPicking(value => !value)} />
      <SavedPins pins={bookmarks.pins} open={openDetail} disabled={bookmarks.disabled} error={bookmarks.error} />
      <details className="w3-control-panel" open>
        <summary>Trip settings</summary>
        <AvailabilityEditor key={zone} zone={zone} value={availability} onChange={changeWindow} />
        {availability && !validWindow && <p role="status">Showing results for the last valid availability window.</p>}
        <details>
          <summary>Travel rules</summary>
          <div className="w3-form-grid">
            {([
              ["maxDailyDriveHours", "Maximum daily driving (hours)", 1, 16],
              ["minimumRestHours", "Minimum overnight rest (hours)", 1, undefined],
              ["contingencyMinutes", "Driving contingency floor (minutes)", 0, undefined],
            ] as const).map(([key, label, min, max]) => <label key={key}>{label}
              <input type="number" min={min} max={max} step={1} value={policy[key]} onChange={event => {
                const number = event.target.valueAsNumber
                if (Number.isInteger(number) && number >= min && (max === undefined || number <= max)) {
                  setPolicy(current => ({ ...current, [key]: number }))
                }
              }} /></label>)}
          </div>
          <p>Elapsed duty over 16 hours carries a separate advisory.</p>
        </details>
      </details>
    </div>
    {discovery && <fieldset className="w3-filters">
      <legend>Filter events</legend>
      <div className="w3-form-grid">
        <label>Date-only events from<input type="date" value={filters.localDateFrom ?? ""}
          onChange={event => changeFilter("localDateFrom", event.target.value || undefined)} /></label>
        <label>Date-only events through<input type="date" value={filters.localDateThrough ?? ""}
          onChange={event => changeFilter("localDateThrough", event.target.value || undefined)} /></label>
        <FilterSelect label="Sport" options={filterOptions.sports} value={filters.sportId}
          onChange={value => changeFilter("sportId", value)} />
        <FilterSelect label="League" options={filterOptions.leagues} value={filters.leagueId}
          onChange={value => changeFilter("leagueId", value)} />
        <FilterSelect label="Team" options={filterOptions.teams} value={filters.teamId}
          onChange={value => changeFilter("teamId", value)} />
      </div>
      {!localDatesValid && <p role="alert">Choose both local dates in chronological order.</p>}
    </fieldset>}
    <div className={discovery ? "w3-discovery-layout" : "w3-planning-layout"}>
      {mode !== "my-routes" && <DiscoveryMap home={origin} venues={discovery ? result?.mapVenues ?? emptyVenues : emptyVenues}
        marks={marks} onViewport={updateBounds} onVenue={id => openDetail({ kind: "venue", id })}
        onPick={picking ? point => { setMapPoint(point); setPicking(false) } : undefined}
        style={props.mapStyle} attribution={props.mapAttribution} route={overlay} regionRef={mapRegion} />}
      {discovery && <section aria-label="Events in this area" className="w3-events">
        <h2>Events in this area</h2>
        <p role="status" className="w3-count">{result
          ? `${result.totalEvents} ${result.totalEvents === 1 ? "event" : "events"} at ${result.totalVenues} ${result.totalVenues === 1 ? "venue" : "venues"}`
          : "Waiting for results…"}</p>
        {search.loading && <p aria-hidden="true">Updating this area…</p>}
        {search.error && <p role="alert">{search.error} <button type="button" onClick={search.refresh}>Retry</button></p>}
        {result && <div aria-busy={search.loading}>
          {result.events.length === 0 && !search.loading && <p>No located events match this view.</p>}
          <ol className="w3-rows">{result.events.map(({ event, venue, distanceMeters }) => <li key={event.id}>
            <button type="button" className="w3-event-link" onClick={() => openDetail({ kind: "event", id: event.id })}>
              {event.name}
            </button>
            <p>{venue?.name} · {venueTime(event)}</p>
            {distanceMeters !== null && <p>{(distanceMeters / 1609.344).toFixed(1)} mi straight-line from origin</p>}
            {props.selections?.[event.id] && <small>Selection · {props.selections[event.id]}</small>}
            {bookmarks.pins.some(pin => pin.eventId === event.id) && <small> · Saved event</small>}
          </li>)}</ol>
          {result.totalUnlocated > 0 && <section className="w3-unlocated">
            <h3>Location unresolved · {result.totalUnlocated}</h3>
            <ul className="w3-plain">{result.unlocated.map(({ event }) => <li key={event.id}>
              <button type="button" className="w3-event-link"
                onClick={() => openDetail({ kind: "event", id: event.id })}>{event.name}</button>
              <p>{event.locationLabel ?? "Venue unresolved"} · {venueTime(event)}</p>
            </li>)}</ul>
          </section>}
          {result.nextCursor && <button type="button" disabled={search.loading}
            onClick={() => void search.loadMore()}>Load more</button>}
        </div>}
      </section>}
      {props.renderPlanning?.({
        launchInput, openExpense: props.onEditExpense,
        openEvent: ref => openDetail({ kind: "event", id: ref.eventId }),
        focusMap: () => {
          mapRegion.current?.focus({ preventScroll: true })
          mapRegion.current?.scrollIntoView({ block: "start" })
        },
      })}
    </div>
    {discovery && <>
      {result && <details className="w3-control-panel">
        <summary>Schedule and road coverage</summary>
        <CoveragePanel rows={result.coverage} roads={result.roadCoverage} leagueLabel={leagueLabel} />
      </details>}
      <DataHealthPanel client={client} leagueLabel={leagueLabel}
        openEvent={id => openDetail({ kind: "event", id })} />
    </>}
    {detail && <Details key={detail.kind + ":" + detail.id} target={detail} client={client} query={query}
      zone={zone} pins={bookmarks.pins} pinsDisabled={bookmarks.disabled} pinsError={bookmarks.error}
      togglePin={bookmarks.toggle} open={openDetail} close={closeDetail} onSelection={props.onSelection}
      onAddToRoute={props.onAddToRoute && (ref => { setDetail(undefined); props.onAddToRoute!(ref) })}
      onParkingEstimate={props.onParkingEstimate && (ref => { setDetail(undefined); props.onParkingEstimate!(ref) })}
      selection={props.selections?.[detail.id]} />}
  </section>
}
