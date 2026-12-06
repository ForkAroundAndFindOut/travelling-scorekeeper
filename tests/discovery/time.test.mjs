import assert from "node:assert/strict"
import test from "node:test"
import { calendarAvailability, displayLocalMinute, intersectAvailability, matchingInstants, offsetLabel, validAvailability } from "../../apps/web/src/discovery/time.ts"
import { routeOverlayFromW4, verifiedGeometry } from "../../apps/web/src/map/routeOverlay.ts"

test("reject nonexistent, invalid and incomplete local dates", () => {
  assert.deepEqual(matchingInstants("2026-03-08T02:30", "America/New_York"), [])
  assert.deepEqual(matchingInstants("2026-02-30T12:00", "America/New_York"), [])
  assert.deepEqual(matchingInstants("", "America/New_York"), [])
})

test("repeat hour has two explicit offsets in chronological order", () => {
  const instants = matchingInstants("2026-11-01T01:30", "America/New_York")
  assert.deepEqual(instants, ["2026-11-01T05:30:00.000Z", "2026-11-01T06:30:00.000Z"])
  assert.deepEqual(instants.map(value => offsetLabel(value, "America/New_York")), ["GMT-04:00", "GMT-05:00"])
  assert.equal(displayLocalMinute(instants[0], "America/Chicago"), "2026-11-01T00:30")
  assert.equal(displayLocalMinute(instants[1], "America/Chicago"), "2026-11-01T01:30")
  assert.equal(validAvailability(instants[1], instants[0]), null)
})

test("half-hour DST transitions also disambiguate", () => {
  assert.deepEqual(matchingInstants("2026-04-05T01:45", "Australia/Lord_Howe"),
    ["2026-04-04T14:45:00.000Z", "2026-04-04T15:15:00.000Z"])
})

test("inclusive game dates use local days and intersect exact availability", () => {
  const fall = calendarAvailability("2026-11-01", "2026-11-01", "America/New_York")
  assert.deepEqual(fall, { fromUtc: "2026-11-01T04:00:00.000Z", untilUtc: "2026-11-02T05:00:00.000Z" })
  const exact = { fromUtc: "2026-11-01T14:00:00Z", untilUtc: "2026-11-02T12:00:00Z" }
  assert.deepEqual(intersectAvailability(fall, exact), { fromUtc: exact.fromUtc, untilUtc: fall.untilUtc })
  const spring = calendarAvailability("2026-03-08", "2026-03-08", "America/New_York")
  assert.deepEqual(spring, { fromUtc: "2026-03-08T05:00:00.000Z", untilUtc: "2026-03-09T04:00:00.000Z" })
  assert.equal(intersectAvailability(spring, exact), null)
})

test("route geometry displays only matching road versions", () => {
  const geometry = { type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: [[0, 0], [1, 1]] } }
  const route = {
    networkVersion: "v3",
    legs: [
      { geometry, networkVersion: "v2" }, { geometry: null, networkVersion: "v3" },
      { geometry, networkVersion: "v3" },
    ],
  }
  assert.deepEqual(verifiedGeometry(route).features, [geometry])
})

test("W4 geometry must agree with the result's ordered endpoints, revisions, and totals", () => {
  const a = { id: "A", coordinateVersion: 2, point: { latitude: 1, longitude: 2 } }
  const b = { id: "B", coordinateVersion: 3, point: { latitude: 3, longitude: 4 } }
  const estimate = {
    pair: { origin: a, destination: b }, networkVersion: "graph-v1",
    status: "ok", durationSeconds: 30, distanceMeters: 100,
  }
  const route = {
    resultId: "fixture-route", networkVersion: "graph-v1",
    stops: [{ name: "B", point: b.point, ref: { eventId: "fixture-event" } }],
    legs: [{ name: "A to B", estimate }],
  }
  const geojson = { type: "LineString", coordinates: [[2, 1], [4, 3]] }
  for (const change of [
    { networkVersion: "graph-old" },
    { distanceMeters: 101 },
    { pair: { origin: b, destination: a } },
    { pair: { origin: a, destination: { ...b, coordinateVersion: 4 } } },
  ]) {
    const overlay = routeOverlayFromW4(route, { legs: [{ estimate: { ...estimate, ...change }, status: "ok", geojson }] })
    assert.equal(overlay.legs[0].geometry, null)
    assert.deepEqual(overlay.stops, route.stops)
  }
  const overlay = routeOverlayFromW4(route, { legs: [{ estimate, status: "ok", geojson }] })
  assert.equal(overlay.legs[0].geometry.geometry, geojson)
})
