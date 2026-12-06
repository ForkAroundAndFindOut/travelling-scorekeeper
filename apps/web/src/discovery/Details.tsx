import { useEffect, useRef, useState } from "react"
import { timeLabel } from "./time"
import type {
  AssignmentRef, Bookmark, BookmarkInput, DiscoveryClient, Event, EventRow, Origin, SearchInput, Selection, Venue, VenueDetail,
} from "./types"

export type DetailTarget = { kind: "event" | "venue"; id: string }

type Props = {
  target: DetailTarget
  client: DiscoveryClient
  query: SearchInput
  zone: string
  pins: Bookmark[]
  pinsDisabled: boolean
  pinsError: string
  togglePin: (pin: BookmarkInput) => Promise<void>
  close: () => void
  open: (target: DetailTarget) => void
  onSelection?: (event: AssignmentRef, selection: Selection) => void
  onAddToRoute?: (event: AssignmentRef, label: string, detail?: string) => void
  onRoute?: boolean
  onStartTrip?: (origin: Origin) => void
  onWorkStatus?: (event: AssignmentRef, label: string) => void
  onParkingEstimate?: (event: AssignmentRef) => void
  selection?: Selection
}

const parkingNames = {
  free: "Free · verified",
  conditional_free: "Conditional free",
  credential_required: "Credential required",
  paid: "Paid",
  unknown: "Unknown",
}

function publicLink(value: string | null | undefined): string | undefined {
  if (!value) return
  try {
    const url = new URL(value)
    if (url.protocol === "https:" || url.protocol === "http:") return url.href
  } catch { /* Keep malformed source links out of the UI. */ }
}

export function venueTime(event: Event) {
  if (event.startUtc && event.venueTimeZone) return timeLabel(event.startUtc, event.venueTimeZone)
  if (event.startUtc) return timeLabel(event.startUtc, "UTC") + " · Venue zone unknown"
  return event.localDate ? event.localDate + " · Time TBD" : "Date and time unknown"
}

function VenueFacts({ venue }: { venue: Venue }) {
  const website = publicLink(venue.websiteUrl)
  const parking = publicLink(venue.parking?.sourceUrl)
  const point = venue.entrance ?? venue.point
  const directions = point && new URLSearchParams({ api: "1", destination: `${point.latitude},${point.longitude}` })
  return <>
    <p>{[venue.address, venue.locality].filter(Boolean).join(" · ") || "Address unknown"}</p>
    {venue.teamIds.length > 0 && <p>Associated teams · {venue.teamIds.join(", ")}</p>}
    <p>
      {website && <a href={website} target="_blank" rel="noreferrer">Venue website</a>}
      {website && directions && " · "}
      {directions && <a href={`https://www.google.com/maps/dir/?${directions}`}
        target="_blank" rel="noreferrer">Directions</a>}
    </p>
    <p><strong>Parking</strong> · {venue.parking ? parkingNames[venue.parking.status] : "Unknown"}</p>
    {venue.parking?.restrictions && <p>{venue.parking.restrictions}</p>}
    {parking && <a href={parking} target="_blank" rel="noreferrer">Official parking source</a>}
    {venue.parking?.verifiedAt && <p>Parking verified {timeLabel(venue.parking.verifiedAt, "UTC")}</p>}
    <p className="w3-muted">{venue.attribution}</p>
  </>
}

export function Details(props: Props) {
  const { target, client, query, zone } = props
  const dialog = useRef<HTMLDialogElement>(null)
  const [data, setData] = useState<{ event?: EventRow; venue?: VenueDetail }>()
  const [error, setError] = useState("")
  const [notes, setNotes] = useState("")
  useEffect(() => {
    dialog.current?.showModal()
    // Parent restores the exact invoking control, including after Escape.
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    if (target.kind === "event") {
      client.event(target.id, controller.signal).then(event => {
        if (!controller.signal.aborted) setData({ event })
      }, fail)
    } else {
      client.venue(target.id, query, controller.signal).then(venue => {
        if (!controller.signal.aborted) setData({ venue })
      }, fail)
    }
    function fail(failure: Error) { if (!controller.signal.aborted) setError(failure.message) }
    return () => controller.abort()
  }, [target, client, query])

  const row = data?.event
  const venue = data?.venue?.venue ?? row?.venue
  const event = row?.event
  const planningAvailable = event?.planningAvailable !== false
  const startingPoint = venue?.entrance ?? venue?.point
  const ref = event ? { eventId: event.id } : undefined
  const venueId = event?.venueId ?? venue?.id
  const bookmark = props.pins.find(pin => event ? pin.eventId === event.id : !pin.eventId && pin.venueId === venueId)

  return <dialog ref={dialog} className="w3-details" aria-label={event?.name ?? venue?.name ?? "Discovery details"}
    onCancel={action => { action.preventDefault(); props.close() }}>
    <button type="button" className="w3-close" onClick={props.close}>Close details</button>
    <h2>{event?.name ?? venue?.name ?? "Discovery details"}</h2>
    {!data && !error && <p role="status">Loading details…</p>}
    {error && <p role="alert">{error}</p>}
    {event && <>
      <p>{venueTime(event)} · {event.timeConfidence} · {event.status.replaceAll("_", " ")}</p>
      {event.startUtc && zone !== event.venueTimeZone && <p>Trip time · {timeLabel(event.startUtc, zone)}</p>}
      {event.neutral && <p>Neutral venue</p>}
      {event.conditional && <p>Conditional event · subject to confirmation</p>}
      {!venue?.point && <p>{event.locationLabel ?? "Location unresolved"}</p>}
      {event.attribution && <p className="w3-muted">{event.attribution}</p>}
      {props.selection && <p>Selection · {props.selection}</p>}
      {ref && <div className="w3-map-actions">
        {planningAvailable && props.onAddToRoute && <button type="button" className="w3-primary" disabled={props.onRoute}
          onClick={() => props.onAddToRoute!(ref, event.name, [venue?.name, venueTime(event)].filter(Boolean).join(" · "))}>
          {props.onRoute ? "Added to route" : "Add to route"}
        </button>}
        {props.onWorkStatus && <button type="button" onClick={() => props.onWorkStatus!(ref, event.name)}>Work status</button>}
        {planningAvailable && props.onSelection && (["required", "preferred", "excluded", "final"] as const).map(selection =>
          <button type="button" key={selection} aria-pressed={selection === props.selection}
            onClick={() => props.onSelection!(ref, selection)}>{selection === "final" ? "Set as final" : `Mark ${selection}`}</button>,
        )}
        {props.onParkingEstimate && (!venue?.parking || venue.parking.status === "unknown") &&
          <button type="button" onClick={() => props.onParkingEstimate!(ref)}>Enter parking estimate</button>}
      </div>}
    </>}
    {venue && <section>
      {event && <h3>{venue.name}</h3>}
      <VenueFacts venue={venue} />
      {planningAvailable && props.onStartTrip && startingPoint && venue.timeZone &&
        <button type="button" onClick={() => props.onStartTrip!({
          point: startingPoint, name: venue.name, timeZone: venue.timeZone!, source: "map_pin",
        })}>Start trip at this venue</button>}
      {event && <button type="button" onClick={() => props.open({ kind: "venue", id: venue.id })}>Venue details</button>}
      {data?.venue && <section>
        <h3>Matching events</h3>
        <ul className="w3-plain">{data.venue.events.map(item => <li key={item.id}>
          <button type="button" onClick={() => props.open({ kind: "event", id: item.id })}>{item.name}</button>
          <p>{venueTime(item)}</p>
        </li>)}</ul>
        {data.venue.events.length === 0 && <p>No events match these filters.</p>}
      </section>}
    </section>}
    {venueId && <section className="w3-bookmark">
      {bookmark?.notes && <p>Bookmark note · {bookmark.notes}</p>}
      {!bookmark && <label>Bookmark note<input maxLength={2000} value={notes}
        onChange={change => setNotes(change.target.value)} /></label>}
      <button type="button" disabled={props.pinsDisabled}
        onClick={() => void props.togglePin({ venueId, eventId: event?.id, notes })}>
        {bookmark ? "Remove" : "Save"} {event ? "event bookmark" : "venue bookmark"}
      </button>
      {props.pinsError && <p role="alert">{props.pinsError}</p>}
    </section>}
  </dialog>
}
