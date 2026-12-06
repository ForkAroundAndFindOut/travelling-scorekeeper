import assert from "node:assert/strict"
import { mkdir } from "node:fs/promises"
import { join } from "node:path"
import { chromium } from "playwright"

const base = "http://127.0.0.1:4183"
const evidence = process.env.W3_EVIDENCE_DIR
const browser = await chromium.launch({
  channel: "chrome", headless: true,
  args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
})
const offsite = new Set()

async function context(options) {
  const session = await browser.newContext(options)
  await session.route("**/*", route => {
    const origin = new URL(route.request().url()).origin
    if (origin === base) return route.continue()
    offsite.add(origin)
    return route.abort()
  })
  return session
}

async function snap(page, name) {
  if (!evidence) return
  await mkdir(evidence, { recursive: true })
  await page.screenshot({ path: join(evidence, name), animations: "disabled", fullPage: true })
}

const text = (page, name) => page.getByText(name, { exact: true })
const button = (page, name) => page.getByRole("button", { name, exact: true })
const count = (page, value) => text(page, value).waitFor()
async function assertNoHorizontalOverflow(page) {
  const size = await page.evaluate(() => ({
    content: document.documentElement.scrollWidth,
    viewport: document.documentElement.clientWidth,
  }))
  assert.ok(size.content <= size.viewport + 1, JSON.stringify(size))
}

try {
  const desktop = await context({
    viewport: { width: 1340, height: 970 },
    permissions: ["geolocation"],
    geolocation: { latitude: 35.802, longitude: -78.67 },
  })
  console.log("Chromium " + browser.version())
  const page = await desktop.newPage()
  page.on("pageerror", error => console.error("Page error:", error))
  // Clean only this script's own fixture rows when rerunning against the same demo DB.
  for (const [collection, owned] of [
    ["pins", row => /^Travel desk fixture (event|venue)$/.test(row.notes)],
    ["origins", row => row.name === "Fixture base"],
  ]) {
    const existing = await desktop.request.get(base + "/api/" + collection)
    for (const row of (await existing.json()).filter(owned)) {
      const removed = await desktop.request.delete(base + "/api/" + collection + "/" + row.id)
      assert.equal(removed.status(), 204)
    }
  }
  await page.goto(base + "/?race=1")
  await count(page, "5 events at 3 venues")
  await page.locator(".maplibregl-canvas").waitFor()
  await page.waitForFunction(() => [...document.querySelectorAll(".w3-cluster, .w3-map-venue")]
    .reduce((sum, marker) => sum + Number(marker.textContent.split(" ")[0]), 0) === 5)
  assert.equal(await page.locator(".w3-rows > li").count(), 5)
  assert.equal(await page.locator(".w3-rows > li").first().getByRole("button").textContent(), "Pine Campus opener")
  await text(page, "Location unresolved · 1").waitFor()
  await snap(page, "desktop-discovery.png")

  const opener = button(page, "Pine Campus opener")
  await opener.focus()
  await page.keyboard.press("Enter")
  await page.getByRole("dialog", { name: "Pine Campus opener" }).waitFor()
  await button(page, "Mark required").click()
  await page.getByLabel("Bookmark note").fill("Travel desk fixture event")
  await button(page, "Save event bookmark").click()
  await button(page, "Remove event bookmark").waitFor()
  await page.keyboard.press("Escape")
  await page.getByRole("dialog").waitFor({ state: "detached" })
  await page.waitForFunction(() => document.activeElement?.textContent === "Pine Campus opener")

  await opener.click()
  await button(page, "Venue details").click()
  await page.getByRole("dialog", { name: "Pine Campus Court" }).waitFor()
  await text(page, "Matching events").waitFor()
  assert.equal(await page.getByRole("dialog").getByRole("listitem").count(), 3)
  await page.getByLabel("Bookmark note").fill("Travel desk fixture venue")
  await button(page, "Save venue bookmark").click()
  await button(page, "Remove venue bookmark").waitFor()
  await page.keyboard.press("Escape")
  console.log("PASS keyboard detail, three-event venue, independent event and venue bookmarks")

  await page.getByLabel("Sport", { exact: true }).selectOption("basketball")
  await page.waitForResponse(reply => reply.url().includes("sportId=basketball"))
  await page.getByLabel("Sport", { exact: true }).selectOption("football")
  await count(page, "1 event at 1 venue")
  await page.waitForTimeout(950)
  await count(page, "1 event at 1 venue")
  await page.getByLabel("Sport", { exact: true }).selectOption("")
  await page.getByLabel("League").selectOption("campus-hoops")
  await count(page, "4 events at 2 venues")
  await page.getByLabel("Team").selectOption("foxes")
  await count(page, "3 events at 1 venue")
  await page.getByLabel("Date-only events from").fill("2026-12-05")
  await count(page, "2 events at 1 venue")
  await page.getByLabel("Date-only events from").fill("2026-12-04")
  await page.getByLabel("Team").selectOption("")
  await page.getByLabel("League").selectOption("")
  await count(page, "5 events at 3 venues")
  console.log("PASS out-of-order reads, sport, league, team and date-only filters")

  const beforePan = await page.locator(".w3-workspace-header p").textContent()
  const canvas = await page.locator(".maplibregl-canvas").boundingBox()
  assert.ok(canvas)
  const moved = page.waitForRequest(request => request.url().includes("/api/events?") &&
    new URL(request.url()).searchParams.has("bbox"))
  await page.mouse.move(canvas.x + canvas.width * .85, canvas.y + canvas.height * .25)
  await page.mouse.down()
  await page.mouse.move(canvas.x + canvas.width * .13, canvas.y + canvas.height * .25, { steps: 8 })
  await page.mouse.up()
  const pan = new URL((await moved).url())
  assert.equal(pan.searchParams.get("originLongitude"), "-78.65")
  assert.equal(await page.locator(".w3-workspace-header p").textContent(), beforePan)
  await text(page, "Saved pins · 2").click()
  await button(page, "Open saved event · Travel desk fixture event").click()
  await page.getByRole("dialog", { name: "Pine Campus opener" }).waitFor()
  await text(page, "Selection · required").waitFor()
  await page.keyboard.press("Escape")
  await button(page, "Back to origin").click()
  await count(page, "5 events at 3 venues")
  console.log("PASS fixed origin on pan, off-screen saved event and selection retained")

  for (let index = 0; index < 7; index++) await button(page, "Zoom out").click()
  await count(page, "7 events at 5 venues")
  await button(page, "Load more").click()
  await button(page, "London neutral game").click()
  await text(page, "Neutral venue").waitFor()
  await page.keyboard.press("Escape")
  await text(page, "Schedule and road coverage").click()
  await text(page, "Verified empty slate for this scope.").waitFor()
  assert.ok(await text(page, "Unknown").count() >= 1)
  await text(page, "Routing coverage · available").waitFor()
  await text(page, "Data health").click()
  await page.locator("section").filter({ has: page.getByRole("heading", { name: "Date unknown", exact: true }) })
    .getByRole("button", { name: "Unannounced date", exact: true }).last().waitFor()
  console.log("PASS counts before paging, international neutral discovery, unknown and verified-empty coverage")

  await text(page, "Starting point · Fixture home").click()
  await button(page, "Use device location").click()
  await page.waitForFunction(() => document.querySelector('input[type=number][min="-90"]').value === "35.802")
  await page.getByLabel("City or address").fill("Fixture Street")
  await button(page, "Search origins").click()
  await button(page, "12 Fixture Street · Raleigh, NC").click()
  await button(page, "Use this point").click()
  await page.getByLabel("Saved origin name").fill("Fixture base")
  await button(page, "Save location").click()
  await button(page, "Use Fixture base").waitFor()
  const departure = page.getByLabel("Earliest departure", { exact: true })
  assert.equal(await departure.inputValue(), "2026-12-04T01:00")
  await departure.fill("2026-03-08T02:30")
  await text(page, "This local time does not exist in America/New_York. Choose a different time.").waitFor()
  await departure.fill("2026-11-01T01:30")
  assert.equal(await button(page, "Explore route options").isDisabled(), true)
  await page.getByLabel("Earliest departure offset").selectOption("2026-11-01T06:30:00.000Z")
  assert.equal(await button(page, "Explore route options").isEnabled(), true)
  await departure.fill("2026-12-04T15:45")
  await page.getByLabel("City or address").fill("Chicago")
  await button(page, "Search origins").click()
  await button(page, "Chicago base · Chicago, IL").click()
  await button(page, "Use this point").click()
  assert.equal(await departure.inputValue(), "2026-12-04T14:45")
  await button(page, "Explore route options").click()
  await text(page, "Availability 2026-12-04T20:45:00.000Z through 2026-12-06T00:00:00Z").waitFor()
  await text(page, "Chicago late game · Final stop").waitFor()
  await text(page, "Pine Campus to River Arena · Road geometry available").waitFor()
  await text(page, "River Arena to Chicago · Road geometry unavailable for this network version").waitFor()
  assert.equal(await page.locator(".w3-stop-marker").count(), 3)
  await button(page, "Fit route").click()
  await button(page, "Add estimate").click()
  await text(page, "Estimate parking-fixture-e for fixture-e in synthetic-route-1").waitFor()
  console.log("PASS device and address origin, DST gap/fold, exact UTC on zone change, route stops, version gating and expense hook")

  const phone = await context({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })
  const small = await phone.newPage()
  await small.goto(base)
  await count(small, "5 events at 3 venues")
  await assertNoHorizontalOverflow(small)
  await text(small, "Starting point · Fixture home").click()
  await button(small, "Use Fixture base").click()
  await text(small, "Starting point · Fixture base").waitFor()
  await text(small, "Saved pins · 2").waitFor()
  await button(small, "Pine Campus opener").click()
  await small.getByRole("dialog", { name: "Pine Campus opener" }).waitFor()
  await snap(small, "phone-detail.png")
  await button(small, "Close details").click()
  console.log("PASS phone detail sheet and saved origin and pins in a fresh browser context")

  await page.goto(base)
  await count(page, "5 events at 3 venues")
  const initialColumns = await page.locator(".w3-discovery-layout").evaluate(node => getComputedStyle(node).gridTemplateColumns.split(" ").length)
  assert.equal(initialColumns, 2)
  await page.evaluate(() => { document.body.style.zoom = "2" })
  await assertNoHorizontalOverflow(page)
  const columns = await page.locator(".w3-discovery-layout").evaluate(node => getComputedStyle(node).gridTemplateColumns.split(" ").length)
  assert.equal(columns, 1)
  await button(page, "Zoom in").focus()
  await page.keyboard.press("Tab")
  assert.equal(await button(page, "Zoom out").evaluate(node => node === document.activeElement), true)
  await button(page, "Compare").click()
  await button(page, "Add estimate").focus()
  await page.keyboard.press("Enter")
  await button(page, "Back to discovery").waitFor()
  await assertNoHorizontalOverflow(page)
  await snap(page, "reflow-200-percent.png")
  console.log("PASS 200% page zoom reflow and keyboard access across comparison and editor")
  assert.deepEqual([...offsite], [])
  console.log("PASS no external requests")
} finally {
  await browser.close()
}
