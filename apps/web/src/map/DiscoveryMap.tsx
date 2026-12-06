import { useEffect, useRef, useState, type Ref } from "react"
import maplibre, { Marker, type GeoJSONSource, type Map as LibreMap, type StyleSpecification } from "maplibre-gl"
import type { FeatureCollection, Point as GeoPoint } from "geojson"
import "maplibre-gl/dist/maplibre-gl.css"
import type { Bounds, MapVenue, Origin, Point, RouteOverlay } from "../discovery/types"
import { fixtureStyle } from "./fixtureStyle"
import { verifiedGeometry } from "./routeOverlay"

type Props = {
  home: Origin | null
  venues: MapVenue[]
  marks: Record<string, string>
  onViewport: (bounds: Bounds) => void
  onUnavailable?: () => void
  onVenue: (id: string) => void
  onPick?: (point: Point) => void
  route?: RouteOverlay
  style?: StyleSpecification
  attribution?: { title: string; url: string }
  regionRef?: Ref<HTMLElement>
}

const defaultCenter: [number, number] = [-78.67, 35.84]
const position = (point: Point): [number, number] => [point.longitude, point.latitude]
const longitude = (value: number) => ((value + 180) % 360 + 360) % 360 - 180

function venueFeatures(rows: MapVenue[]): FeatureCollection<GeoPoint> {
  return {
    type: "FeatureCollection",
    features: rows.flatMap(({ venue, eventCount }) => venue.point ? [{
      type: "Feature",
      geometry: { type: "Point", coordinates: position(venue.point) },
      properties: { id: venue.id, name: venue.name, eventCount },
    }] : []),
  }
}

function dataSource(map: LibreMap, id: string) {
  return map.getSource<GeoJSONSource>(id)
}

export function DiscoveryMap(props: Props) {
  const host = useRef<HTMLDivElement>(null)
  const map = useRef<LibreMap | null>(null)
  const latest = useRef(props)
  latest.current = props
  const [available, setAvailable] = useState(true)
  const [ready, setReady] = useState(false)
  const [showRoute, setShowRoute] = useState(true)

  useEffect(() => {
    let instance: LibreMap
    try {
      instance = new maplibre.Map({
        container: host.current!,
        style: props.style ?? fixtureStyle,
        center: latest.current.home ? position(latest.current.home.point) : defaultCenter,
        zoom: 8,
        maxPitch: 0,
        attributionControl: false,
        dragRotate: false,
        renderWorldCopies: true,
      })
    } catch {
      setAvailable(false)
      setReady(false)
      latest.current.onUnavailable?.()
      return
    }
    setAvailable(true)
    map.current = instance
    const resize = new ResizeObserver(() => instance.resize())
    resize.observe(host.current!)
    function reportBounds() {
      if (!host.current?.clientWidth || !host.current?.clientHeight) return
      const bounds = instance.getBounds()
      const fullWorld = bounds.getEast() - bounds.getWest() >= 360
      latest.current.onViewport([
        fullWorld ? -180 : longitude(bounds.getWest()),
        Math.max(-90, bounds.getSouth()),
        fullWorld ? 180 : longitude(bounds.getEast()),
        Math.min(90, bounds.getNorth()),
      ])
    }
    instance.on("moveend", reportBounds)
    instance.on("click", ({ lngLat }) => {
      latest.current.onPick?.({ latitude: lngLat.lat, longitude: lngLat.wrap().lng })
    })
    instance.on("load", () => {
      instance.addSource("w3-route", { type: "geojson", data: verifiedGeometry(undefined) })
      instance.addLayer({ id: "w3-route-case", source: "w3-route", type: "line",
        paint: { "line-color": "#fff", "line-width": 8 }, layout: { "line-cap": "round" } })
      instance.addLayer({ id: "w3-route-line", source: "w3-route", type: "line",
        paint: { "line-color": "#713d92", "line-width": 4 }, layout: { "line-cap": "round" } })
      instance.addSource("w3-venues", {
        type: "geojson", data: venueFeatures(latest.current.venues), cluster: true,
        clusterRadius: 42, clusterMaxZoom: 14,
        clusterProperties: { eventCount: ["+", ["get", "eventCount"]] },
      })
      // HTML marker buttons render over a queryable circle layer without remote glyphs.
      instance.addLayer({ id: "w3-venue-symbol", source: "w3-venues", type: "circle",
        paint: { "circle-color": "#8b4827", "circle-opacity": 0.1, "circle-radius": 6 } })
      setReady(true)
      reportBounds()
    })
    return () => {
      setReady(false)
      resize.disconnect()
      map.current = null
      instance.remove()
    }
  }, [props.style])

  useEffect(() => {
    if (!ready || !map.current) return
    const instance = map.current
    const markers = new Map<string, { marker: Marker; element: HTMLButtonElement }>()
    function syncMarkers() {
      const visible = new Set<string>()
      for (const feature of instance.queryRenderedFeatures({ layers: ["w3-venue-symbol"] })) {
        if (feature.geometry.type !== "Point") continue
        const values = feature.properties
        const isCluster = values.cluster === true
        const id = isCluster ? String(values.cluster_id) : String(values.id)
        const key = (isCluster ? "cluster:" : "venue:") + id
        if (visible.has(key)) continue
        visible.add(key)
        const [lng, lat] = feature.geometry.coordinates
        let record = markers.get(key)
        if (!record) {
          const element = document.createElement("button")
          element.type = "button"
          element.addEventListener("click", async event => {
            event.stopPropagation()
            if (latest.current.onPick) {
              const point = markers.get(key)?.marker.getLngLat()
              if (point) latest.current.onPick({ latitude: point.lat, longitude: point.wrap().lng })
            } else if (isCluster) {
              try {
                const zoom = await dataSource(instance, "w3-venues")?.getClusterExpansionZoom(Number(id))
                if (map.current === instance && zoom !== undefined) instance.easeTo({ center: [lng, lat], zoom })
              } catch { /* An intervening viewport query may have replaced this cluster. */ }
            } else latest.current.onVenue(id)
          })
          record = { element, marker: new Marker({ element }).setLngLat([lng, lat]).addTo(instance) }
          markers.set(key, record)
        }
        const count = Number(values.eventCount)
        const mark = latest.current.marks[id]
        record.element.className = isCluster ? "w3-cluster" : "w3-map-venue"
        record.element.textContent = isCluster ? String(count) : [String(count), mark].filter(Boolean).join(" ")
        record.element.setAttribute("aria-label",
          isCluster ? `Zoom to ${count} matching events` :
            `${values.name}, ${count} matching ${count === 1 ? "event" : "events"}${mark ? ", " + mark : ""}`)
      }
      for (const [key, record] of markers) {
        if (!visible.has(key)) {
          if (document.activeElement === record.element) instance.getCanvas().focus()
          record.marker.remove()
          markers.delete(key)
        }
      }
    }
    instance.on("idle", syncMarkers)
    syncMarkers()
    return () => {
      instance.off("idle", syncMarkers)
      markers.forEach(({ marker }) => marker.remove())
    }
  }, [ready])

  useEffect(() => {
    if (!ready) return
    dataSource(map.current!, "w3-venues")?.setData(venueFeatures(props.venues))
  }, [ready, props.venues, props.marks])

  useEffect(() => {
    if (!ready || !map.current) return
    const instance = map.current
    dataSource(instance, "w3-route")?.setData(verifiedGeometry(showRoute ? props.route : undefined))
    const markers: Marker[] = []
    function addMarker(point: Point, label: string, title: string, className: string) {
      const element = document.createElement("span")
      element.className = className
      element.textContent = label
      element.title = title
      element.setAttribute("aria-hidden", "true")
      markers.push(new Marker({ element }).setLngLat(position(point)).addTo(instance))
    }
    const home = (showRoute ? props.route?.origin : undefined) ?? props.home?.point
    if (home) addMarker(home, "Home", props.home?.name ?? "Route origin", "w3-home-marker")
    if (showRoute) props.route?.stops.forEach((stop, index) => {
      if (stop.point) addMarker(stop.point, `${index + 1}${stop.final ? " ⚑" : ""}`,
        stop.name, "w3-stop-marker")
    })
    return () => markers.forEach(marker => marker.remove())
  }, [ready, props.home, props.route, showRoute])

  const homeLat = props.home?.point.latitude
  const homeLon = props.home?.point.longitude
  useEffect(() => {
    if (ready && homeLon !== undefined && homeLat !== undefined) {
      map.current?.jumpTo({ center: [homeLon, homeLat], zoom: 8 })
    }
  }, [ready, homeLat, homeLon])

  function centerRoute() {
    if (!map.current || !props.route) return
    const points = [props.route.origin, ...props.route.stops.map(stop => stop.point)]
      .filter((point): point is Point => point != null)
    if (!points.length) return
    const bounds = new maplibre.LngLatBounds()
    points.forEach(point => bounds.extend(position(point)))
    map.current.fitBounds(bounds, { padding: 44, maxZoom: 12 })
  }

  return <section className="w3-map" aria-label="Discovery map" ref={props.regionRef} tabIndex={-1}>
    <div className="w3-map-actions">
      <button type="button" disabled={!ready} onClick={() => map.current?.zoomIn()}>Zoom in</button>
      <button type="button" disabled={!ready} onClick={() => map.current?.zoomOut()}>Zoom out</button>
      {props.home && <button type="button" disabled={!ready}
        onClick={() => map.current?.easeTo({ center: position(props.home!.point), zoom: 8 })}>Back to origin</button>}
      {props.route && <>
        <button type="button" disabled={!ready} onClick={centerRoute}>Fit route</button>
        <label><input type="checkbox" checked={showRoute} onChange={event => setShowRoute(event.target.checked)} /> Show route</label>
      </>}
    </div>
    {props.onPick && <p role="status">Click the map to choose an origin or enter coordinates.</p>}
    {!available && <p role="status">Interactive map unavailable. Use the event list and coordinate fields.</p>}
    <div ref={host} className="w3-map-canvas" hidden={!available} />
    <div className="w3-map-footer">
      {props.attribution ? <a href={props.attribution.url}>{props.attribution.title}</a> : "Synthetic basemap"}
      {!props.attribution && showRoute && props.route?.networkVersion.startsWith("osrm-ch-") &&
        verifiedGeometry(props.route).features.length > 0 && <>
          {" · "}<a href="https://www.openstreetmap.org/copyright">Road data © OpenStreetMap contributors</a>
        </>}
    </div>
    {props.route && showRoute && <details className="w3-route-key" open>
      <summary>Route stops · {props.route.networkVersion}</summary>
      <ol>{props.route.stops.map(stop => <li key={stop.ref.eventId + ":" + (stop.ref.sessionId ?? "")}>
        {stop.name}{stop.final && " · Final stop"}{!stop.point && " · Location unresolved"}
      </li>)}</ol>
      {props.route.legs.length === 0 ? <p>Road geometry unavailable.</p> : <ul>{props.route.legs.map((leg, index) =>
        <li key={index}>{leg.name} · {leg.geometry && leg.networkVersion === props.route!.networkVersion
          ? "Road geometry available" : leg.networkVersion && leg.networkVersion !== props.route!.networkVersion
            ? "Road geometry unavailable for this network version" : "Road geometry unavailable for this leg"}</li>,
      )}</ul>}
    </details>}
  </section>
}
