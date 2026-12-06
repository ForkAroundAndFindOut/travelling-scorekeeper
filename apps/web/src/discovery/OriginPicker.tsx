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
  const [locating, setLocating] = useState(false)
  const [coordinatesOpen, setCoordinatesOpen] = useState(false)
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

  function cancelLocation() {
    locationRequest.current++
    zoneRequest.current?.abort()
    setLocating(false)
  }

  function loadPoint(point: Point, kind: "map_pin" | "device") {
    cancelLocation()
    const controller = new AbortController()
    zoneRequest.current = controller
    const deviceZone = kind === "device" ? Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC" : ""
    const deviceOrigin: Origin = { name: "My location", point, source: kind, timeZone: deviceZone }
    setName("")
    setLat(String(point.latitude))
    setLon(String(point.longitude))
    setZone(deviceZone)
    setZones([])
    setSource(kind)
    setCanSave(true)
    setError("")
    if (kind === "device") onChange(deviceOrigin)
    else setCoordinatesOpen(true)
    setFeedback("Checking the starting point’s time zone…")
    function applyZones(choices: string[]) {
      if (controller.signal.aborted) return
      setZones(choices)
      if (choices.length === 1) {
        setZone(choices[0])
        if (kind === "device" && choices[0] !== deviceZone) onChange({ ...deviceOrigin, timeZone: choices[0] })
        setFeedback(kind === "device" ? "Your location is the active starting point." : "")
      } else if (kind === "device") {
        setCoordinatesOpen(true)
        if (choices.length && !choices.includes(deviceZone)) setZone("")
        setFeedback(choices.length
          ? "Confirm the time zone for your location."
          : `Using your device time zone (${deviceZone}). You can change it below.`)
      } else {
        setFeedback(choices.length ? "Choose the time zone for this point." : "Enter the IANA time zone for this point.")
      }
    }
    void client.resolveZones(point, controller.signal).then(applyZones, () => applyZones([]))
  }

  function editCoordinates(set: (value: string) => void, value: string) {
    cancelLocation()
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
      setError("Location is unavailable. Search for a city or address, drop a pin, enter coordinates, or choose a saved origin.")
      return
    }
    cancelLocation()
    setError("")
    setFeedback("")
    setLocating(true)
    const request = ++locationRequest.current
    navigator.geolocation.getCurrentPosition(position => {
      if (locationRequest.current === request) {
        loadPoint({ latitude: position.coords.latitude, longitude: position.coords.longitude }, "device")
      }
    }, failure => {
      if (locationRequest.current !== request) return
      setLocating(false)
      setError(failure.code === 1
        ? "Location permission was denied. Try a saved origin, city or address, map pin, or coordinates."
        : "Location is unavailable. Try a saved origin, city or address, map pin, or coordinates.")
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
    cancelLocation()
    onChange({ name: name.trim() || (source === "device" ? "My location" : "Selected origin"),
      point: { latitude, longitude }, source, timeZone: zone.trim() })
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

  return <>
    <div className="w3-origin-actions">
      <button className="w3-primary" type="button" disabled={locating}
        onClick={useDeviceLocation}>{locating ? "Finding your location…" : "Use my location"}</button>
      {canPick && <button type="button" aria-pressed={picking}
        onClick={() => { cancelLocation(); onPick() }}>{picking ? "Cancel map pin" : "Drop a map pin"}</button>}
    </div>
    {feedback && <p role="status">{feedback}</p>}
    {error && <p role="alert">{error}</p>}
    {value && <section className="w3-active-origin" aria-label="Active starting point">
      <strong>{value.name}</strong>
      <p>{value.timeZone} · {value.point.latitude.toFixed(4)}, {value.point.longitude.toFixed(4)}</p>
    </section>}
    {saved.length > 0 && <details className="w3-control-panel">
      <summary>Saved origins</summary>
      <ul className="w3-plain">
      {saved.map(origin => <li key={origin.id}>
        <button type="button" onClick={() => {
          cancelLocation()
          setName(origin.name)
          setLat(String(origin.point.latitude))
          setLon(String(origin.point.longitude))
          setZone(origin.timeZone)
          setZones([])
          setSource(origin.source)
          setCanSave(true)
          setFeedback("")
          setError("")
          onChange(origin)
        }}>
          Use {origin.name}
        </button>{" "}
        <button type="button" disabled={busy} onClick={() => void remove(origin.id)}
          aria-label={`Remove saved origin ${origin.name}`}>Remove</button>
        {origin.attribution && <small> · {origin.attributionUrl
          ? <a href={origin.attributionUrl}>{origin.attribution}</a> : origin.attribution}</small>}
      </li>)}
      </ul>
    </details>}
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
            cancelLocation()
            setName(candidate.label); setLat(String(candidate.point.latitude)); setLon(String(candidate.point.longitude))
            setZones(candidate.timeZones); setZone(candidate.timeZones.length === 1 ? candidate.timeZones[0] : "")
            setSource("geocoded"); setCanSave(result.canSave); setFeedback(""); setError("")
            setCoordinatesOpen(true)
          }}>{candidate.label} · {candidate.locality ?? "Locality unknown"}</button></li>,
        )}</ul>}
      {result.attribution && (result.attributionUrl ? <a href={result.attributionUrl}>{result.attribution}</a> : result.attribution)}
    </div>}
    <details className="w3-control-panel" open={coordinatesOpen}
      onToggle={event => setCoordinatesOpen(event.currentTarget.open)}>
      <summary>Coordinates and time zone</summary>
      <form className="w3-form-grid" onSubmit={usePoint}>
      <label>Latitude<input type="number" min="-90" max="90" step="any" required value={lat}
        onChange={event => editCoordinates(setLat, event.target.value)} /></label>
      <label>Longitude<input type="number" min="-180" max="180" step="any" required value={lon}
        onChange={event => editCoordinates(setLon, event.target.value)} /></label>
      <label>IANA time zone{zones.length > 1
        ? <select required value={zone} onChange={event => { cancelLocation(); setZone(event.target.value) }}>
          <option value="">Choose time zone</option>
          {zones.map(option => <option key={option}>{option}</option>)}
        </select>
        : <input required placeholder="America/New_York" value={zone}
          onChange={event => { cancelLocation(); setZone(event.target.value) }} />}</label>
      <button type="submit">Use this point</button>
      </form>
    </details>
    {value && <details className="w3-control-panel">
      <summary>Save this starting point</summary>
    <div className="w3-form-grid">
      <label>Saved origin name<input value={name} maxLength={120} onChange={event => setName(event.target.value)} /></label>
      <button type="button" disabled={!value || !name.trim() || busy || !canSave}
        onClick={() => void save()}>Save location</button>
    </div>
    </details>}
  </>
}
