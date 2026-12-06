import { useEffect, useRef, useState, type FormEvent } from "react"
import type { DiscoveryClient, LookupResults, NamedOrigin, Origin, Point } from "./types"

type Props = {
  client: DiscoveryClient
  value: Origin | null
  onChange: (origin: Origin) => void
  mapPoint: Point | null
  picking: boolean
  canPick: boolean
  onPick: () => void
}

export function OriginPicker({ client, value, onChange, mapPoint, picking, canPick, onPick }: Props) {
  const [query, setQuery] = useState("")
  const [result, setResult] = useState<LookupResults>()
  const [saved, setSaved] = useState<NamedOrigin[]>([])
  const [name, setName] = useState("")
  const [lat, setLat] = useState("")
  const [lon, setLon] = useState("")
  const [zone, setZone] = useState("")
  const [zones, setZones] = useState<string[]>([])
  const [source, setSource] = useState<Origin["source"]>("manual")
  const [canSave, setCanSave] = useState(true)
  const [feedback, setFeedback] = useState("")
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const lookup = useRef<AbortController | null>(null)
  const zoneRequest = useRef<AbortController | null>(null)
  const locationRequest = useRef(0)

  useEffect(() => {
    const controller = new AbortController()
    client.origins(controller.signal).then(setSaved, failure => {
      if (!controller.signal.aborted) setError(failure.message)
    })
    return () => {
      controller.abort()
      lookup.current?.abort()
      zoneRequest.current?.abort()
      locationRequest.current++
    }
  }, [client])

  useEffect(() => {
    if (mapPoint) loadPoint(mapPoint, "map_pin")
    // A fresh map click is the only automatic coordinate edit.
  }, [mapPoint])

  function reportError(failure: unknown) {
    setError((failure as Error).message)
  }

  function loadPoint(point: Point, kind: Origin["source"]) {
    const controller = new AbortController()
    zoneRequest.current?.abort()
    zoneRequest.current = controller
    setLat(String(point.latitude))
    setLon(String(point.longitude))
    setZone("")
    setZones([])
    setSource(kind)
    setCanSave(true)
    setError("")
    setFeedback("Checking time zone…")
    client.resolveZones(point, controller.signal).then(choices => {
      if (controller.signal.aborted) return
      setZones(choices)
      if (choices.length === 1) setZone(choices[0])
      setFeedback(choices.length === 0 ? "Enter the IANA time zone for this point." : "")
    }, failure => {
      if (!controller.signal.aborted) {
        setFeedback("Enter the IANA time zone for this point.")
        reportError(failure)
      }
    })
  }

  function editCoordinates(set: (value: string) => void, value: string) {
    zoneRequest.current?.abort()
    set(value)
    setZone("")
    setZones([])
    setSource("manual")
    setCanSave(true)
    setFeedback("")
  }

  async function search(event: FormEvent) {
    event.preventDefault()
    lookup.current?.abort()
    const controller = new AbortController()
    lookup.current = controller
    setError("")
    setResult(undefined)
    try {
      const response = await client.searchOrigins(query.trim(), controller.signal)
      if (!controller.signal.aborted) setResult(response)
    } catch (failure) {
      if (!controller.signal.aborted) reportError(failure)
    }
  }

  function useDeviceLocation() {
    if (!navigator.geolocation) {
      setError("Device location is unavailable. Search or enter coordinates.")
      return
    }
    const request = ++locationRequest.current
    navigator.geolocation.getCurrentPosition(position => {
      if (locationRequest.current === request) {
        loadPoint({ latitude: position.coords.latitude, longitude: position.coords.longitude }, "device")
      }
    }, () => {
      if (locationRequest.current === request) setError("Device location is unavailable. Search or enter coordinates.")
    }, { timeout: 7000, maximumAge: 0 })
  }

  function usePoint(event: FormEvent) {
    event.preventDefault()
    const latitude = Number(lat), longitude = Number(lon)
    if (!lat || !lon || !Number.isFinite(latitude) || !Number.isFinite(longitude) ||
        Math.abs(latitude) > 90 || Math.abs(longitude) > 180) {
      setError("Enter valid latitude and longitude.")
      return
    }
    try {
      new Intl.DateTimeFormat("en", { timeZone: zone.trim() })
    } catch {
      setError("Enter a valid IANA time zone, for example America/New_York.")
      return
    }
    onChange({ name: name.trim() || "Selected origin", point: { latitude, longitude }, source, timeZone: zone.trim() })
    setError("")
    setFeedback("Origin updated.")
  }

  async function save() {
    if (!value || !name.trim() || busy) return
    setBusy(true)
    setError("")
    try {
      const origin = await client.saveOrigin({
        name: name.trim(), point: value.point, timeZone: value.timeZone, source: value.source,
      })
      setSaved(rows => [origin, ...rows.filter(row => row.id !== origin.id)])
      onChange(origin)
      setFeedback("Origin saved.")
    } catch (failure) {
      reportError(failure)
    } finally {
      setBusy(false)
    }
  }

  async function remove(id: string) {
    setBusy(true)
    setError("")
    try {
      await client.deleteOrigin(id)
      setSaved(rows => rows.filter(row => row.id !== id))
      setFeedback("Saved origin removed.")
    } catch (failure) {
      reportError(failure)
    } finally {
      setBusy(false)
    }
  }

  return <details className="w3-control-panel">
    <summary>Starting point · {value?.name ?? "Choose an origin"}</summary>
    {value && <p>{value.timeZone} · {value.point.latitude.toFixed(4)}, {value.point.longitude.toFixed(4)}</p>}
    {saved.length > 0 && <ul className="w3-plain">
      {saved.map(origin => <li key={origin.id}>
        <button type="button" onClick={() => { setName(origin.name); setCanSave(true); onChange(origin) }}>
          Use {origin.name}
        </button>{" "}
        <button type="button" disabled={busy} onClick={() => void remove(origin.id)}
          aria-label={`Remove saved origin ${origin.name}`}>Remove</button>
        {origin.attribution && <small> · {origin.attributionUrl
          ? <a href={origin.attributionUrl}>{origin.attribution}</a> : origin.attribution}</small>}
      </li>)}
    </ul>}
    <form className="w3-form-grid" onSubmit={search}>
      <label>City or address<input value={query} maxLength={180} minLength={2} required
        onChange={event => setQuery(event.target.value)} /></label>
      <button type="submit">Search origins</button>
    </form>
    {result && <div>
      {result.status === "unavailable" ? <p>Lookup unavailable. Enter coordinates or choose a point on the map.</p> :
        result.candidates.length === 0 ? <p>No matching cities or addresses.</p> :
        <ul className="w3-plain">{result.candidates.map((candidate, index) =>
          <li key={index}><button type="button" onClick={() => {
            zoneRequest.current?.abort()
            setName(candidate.label); setLat(String(candidate.point.latitude)); setLon(String(candidate.point.longitude))
            setZones(candidate.timeZones); setZone(candidate.timeZones.length === 1 ? candidate.timeZones[0] : "")
            setSource("geocoded"); setCanSave(result.canSave); setFeedback("")
          }}>{candidate.label} · {candidate.locality ?? "Locality unknown"}</button></li>,
        )}</ul>}
      {result.attribution && (result.attributionUrl ? <a href={result.attributionUrl}>{result.attribution}</a> : result.attribution)}
    </div>}
    <div className="w3-map-actions">
      <button type="button" onClick={useDeviceLocation}>Use device location</button>
      {canPick && <button type="button" aria-pressed={picking} onClick={onPick}>Drop a map pin</button>}
    </div>
    <form className="w3-form-grid" onSubmit={usePoint}>
      <label>Latitude<input type="number" min="-90" max="90" step="any" required value={lat}
        onChange={event => editCoordinates(setLat, event.target.value)} /></label>
      <label>Longitude<input type="number" min="-180" max="180" step="any" required value={lon}
        onChange={event => editCoordinates(setLon, event.target.value)} /></label>
      <label>IANA time zone{zones.length > 1
        ? <select required value={zone} onChange={event => setZone(event.target.value)}>
          <option value="">Choose time zone</option>
          {zones.map(option => <option key={option}>{option}</option>)}
        </select>
        : <input required placeholder="America/New_York" value={zone}
          onChange={event => setZone(event.target.value)} />}</label>
      <button type="submit">Use this point</button>
    </form>
    <div className="w3-form-grid">
      <label>Saved origin name<input value={name} maxLength={120} onChange={event => setName(event.target.value)} /></label>
      <button type="button" disabled={!value || !name.trim() || busy || !canSave}
        onClick={() => void save()}>Save location</button>
    </div>
    {feedback && <p role="status">{feedback}</p>}
    {error && <p role="alert">{error}</p>}
  </details>
}
