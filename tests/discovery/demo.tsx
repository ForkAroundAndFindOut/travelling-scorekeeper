import { useState } from "react"
import { createRoot } from "react-dom/client"
import { createDiscoveryClient } from "../../apps/web/src/discovery/client"
import { DiscoveryWorkspace } from "../../apps/web/src/discovery/DiscoveryWorkspace"
import type { FilterOptions, RouteOverlay, Selection } from "../../apps/web/src/discovery/types"
import type { RoadGeometryRequest, SelectedRoute } from "../../apps/web/src/map/routeOverlay"

const testRace = new URLSearchParams(location.search).has("race")
const client = createDiscoveryClient("/api", async (path, init) => {
  if (path === "/api/routes/geometry") {
    const request: RoadGeometryRequest = JSON.parse(String(init?.body))
    if (request.networkVersion !== fixtureRoute.networkVersion || request.pairs.length !== 2) {
      return new Response(JSON.stringify({ message: "Unexpected synthetic route request" }), { status: 422 })
    }
    return Response.json({ legs: fixtureRoute.legs.map((leg, index) => ({
      estimate: { ...selectedFixture.legs[index].estimate, pair: request.pairs[index], networkVersion: leg.networkVersion },
      status: "ok", geojson: leg.geometry?.geometry,
    })) })
  }
  if (testRace && typeof path === "string" && path.includes("sportId=basketball")) {
    // Simulate an older response from an adapter that cannot cancel its in-flight read.
    const reply = await fetch(path, { ...init, signal: undefined })
    await new Promise(resolve => setTimeout(resolve, 800))
    return reply
  }
  return fetch(path, init)
})
const options: FilterOptions = {
  sports: [{ id: "basketball", label: "Basketball" }, { id: "football", label: "Football" }],
  leagues: [
    { id: "campus-hoops", label: "Campus Hoops" }, { id: "campus-football", label: "Campus Football" },
    { id: "empty-league", label: "Verified Empty League" }, { id: "future-league", label: "Unpublished League" },
  ],
  teams: ["owls", "otters", "bears", "foxes", "rivers", "herons"].map(id => ({ id, label: id[0].toUpperCase() + id.slice(1) })),
}
const fixtureRoute: RouteOverlay = {
  resultId: "synthetic-route-1", networkVersion: "synthetic-regional-1",
  origin: { latitude: 35.79, longitude: -78.65 },
  stops: [
    { ref: { eventId: "fixture-a" }, name: "Pine Campus opener", point: { latitude: 35.79, longitude: -78.65 } },
    { ref: { eventId: "fixture-e" }, name: "River rivalry", point: { latitude: 35.999, longitude: -78.90 } },
    { ref: { eventId: "fixture-f" }, name: "Chicago late game", point: { latitude: 41.88, longitude: -87.63 }, final: true },
  ],
  legs: [
    { name: "Pine Campus to River Arena", networkVersion: "synthetic-regional-1", geometry: {
      type: "Feature", properties: {}, geometry: { type: "LineString",
        coordinates: [[-78.65, 35.79], [-78.75, 35.85], [-78.90, 35.999]] },
    } },
    { name: "River Arena to Chicago", networkVersion: "synthetic-old", geometry: {
      type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: [[-78.90, 35.999], [-87.63, 41.88]] },
    } },
  ],
}
const routePoints = [
  { id: "fixture-court", point: fixtureRoute.stops[0].point!, coordinateVersion: 1 },
  { id: "fixture-river", point: fixtureRoute.stops[1].point!, coordinateVersion: 1 },
  { id: "fixture-lake", point: fixtureRoute.stops[2].point!, coordinateVersion: 1 },
]
const selectedFixture: SelectedRoute = {
  ...fixtureRoute,
  legs: fixtureRoute.legs.map((leg, index) => ({
    name: leg.name,
    estimate: {
      pair: { origin: routePoints[index], destination: routePoints[index + 1] },
      networkVersion: fixtureRoute.networkVersion, status: "ok", durationSeconds: 1800, distanceMeters: 25_000,
    },
  })),
}

function Demo() {
  const [mode, setMode] = useState<"discovery" | "compare" | "my-routes">("discovery")
  const [selections, setSelections] = useState<Record<string, Selection>>({})
  const [message, setMessage] = useState("")
  return <>
    <nav aria-label="Workspace modes">
      <button onClick={() => setMode("discovery")}>Discovery</button>
      <button onClick={() => setMode("compare")}>Compare</button>
      <button onClick={() => setMode("my-routes")}>My routes</button>
    </nav>
    <DiscoveryWorkspace client={client} filterOptions={options} mode={mode}
      initialOrigin={{ name: "Fixture home", point: { latitude: 35.79, longitude: -78.65 },
        timeZone: "America/New_York", source: "manual" }}
      initialAvailability={{ fromUtc: "2026-12-04T06:00:00Z", untilUtc: "2026-12-06T00:00:00Z" }}
      initialFilters={{ localDateFrom: "2026-12-04", localDateThrough: "2026-12-05" }}
      selections={selections}
      selectedRoute={mode === "compare" ? selectedFixture : undefined}
      onSelection={(ref, selection) => setSelections(current => ({ ...current, [ref.eventId]: selection }))}
      onAddToRoute={ref => { setMessage("Editing " + ref.eventId); setMode("my-routes") }}
      onParkingEstimate={ref => setMessage("Parking estimate for " + ref.eventId)}
      onExploreRoutes={input => { setMessage(`Availability ${input.availability.fromUtc} through ${input.availability.untilUtc}`); setMode("compare") }}
      onEditExpense={target => {
        setMessage(`Estimate ${target.expenseLineId} for ${target.assignmentRef.eventId} in ${target.resultId}`)
        setMode("my-routes")
      }}
      renderPlanning={({ openExpense }) =>
        mode === "discovery" ? null : <section>
          <output>{message}</output>
          {mode === "compare" && <button onClick={() => openExpense?.({
            resultId: fixtureRoute.resultId, assignmentRef: { eventId: "fixture-e" }, expenseLineId: "parking-fixture-e",
          })}>Add estimate</button>}
          {mode === "my-routes" && <button onClick={() => setMode("discovery")}>Back to discovery</button>}
        </section>}
    />
  </>
}

createRoot(document.getElementById("root")!).render(<Demo />)
