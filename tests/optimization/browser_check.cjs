const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const runtime = path.resolve(process.argv[2] || ".");
const deps = path.join(runtime, "node_modules");
const esbuild = require(path.join(deps, "esbuild"));
const { chromium } = require(path.join(deps, "playwright-core"));
const scratch = fs.mkdtempSync(path.join(runtime, "browser-"));
const file = path.join(scratch, "index.html");
const pageUrl = pathToFileURL(file).href;

esbuild.buildSync({
  entryPoints: [path.join(__dirname, "browser_entry.tsx")],
  bundle: true,
  jsx: "automatic",
  nodePaths: [deps],
  outfile: path.join(scratch, "app.js"),
});
const env = { ...process.env, PYTHONPATH: path.resolve(__dirname, "../..") };
execFileSync(process.env.W8_PYTHON || "python", ["-B", path.join(__dirname, "emit_ui_fixture.py"),
  path.join(scratch, "fixture.js")], { env, stdio: "inherit" });
fs.writeFileSync(file, [
  "<!doctype html><html lang='en'><meta charset='utf-8'><title>Synthetic travel comparison</title>",
  "<meta name='viewport' content='width=device-width, initial-scale=1'>",
  "<link rel='stylesheet' href='app.css'><main id='root'></main>",
  "<script src='fixture.js'></script><script src='app.js'></script></html>",
].join(""));

async function run() {
  const browser = await chromium.launch({ headless: true });
  const measurements = [];
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 920 } });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(pageUrl);
    const firstRoute = page.getByRole("article", { name: "East", exact: true }).first();
    const map = firstRoute.getByRole("button", { name: "Show route on map" });
    await map.focus();
    await page.keyboard.press("Enter");
    assert.equal(await map.getAttribute("aria-pressed"), "true");
    await page.keyboard.press("Tab");
    assert.equal(await page.evaluate(() => document.activeElement.textContent), "View details");
    await page.keyboard.press("Enter");
    await page.keyboard.press("Tab");
    assert.equal(await page.evaluate(() => document.activeElement.textContent), "Use this route");
    await page.keyboard.press("Enter");
    let actions = await page.evaluate(() => window.syntheticActions);
    assert.deepEqual(actions.map((action) => action.kind), ["overlay", "details", "adoption-preview"]);
    assert.equal(actions[0].data.networkVersion, "synthetic-roads-1");
    assert.equal(actions[0].data.legs.length, 3);
    assert.equal(actions[0].data.resultId, actions[2].data.resultId);
    assert.deepEqual(actions[0].data.orderedRefs.map((ref) => ref.eventId), ["anchor", "east-first", "east-final"]);
    assert.equal(await page.locator("section > .scorekeeper-route-grid > article").count(), 3);
    for (const [layout, width, zoom, expectedColumns] of [
      ["desktop", 1280, 1, 3], ["phone", 390, 1, 1], ["text-and-layout-200-percent", 1280, 2, 2],
    ]) {
      await page.setViewportSize({ width, height: 920 });
      await page.evaluate((scale) => { document.documentElement.style.zoom = String(scale); }, zoom);
      const layoutState = await page.evaluate(() => ({
        overflow: document.documentElement.scrollWidth > window.innerWidth,
        columns: getComputedStyle(document.querySelector(".scorekeeper-route-grid")).gridTemplateColumns.split(" ")
          .filter((track) => Number.parseFloat(track) > 0).length,
        focusedControl: document.activeElement.textContent,
      }));
      assert.equal(layoutState.overflow, false);
      assert.equal(layoutState.columns, expectedColumns);
      assert.equal(layoutState.focusedControl, "Use this route");
      measurements.push({ layout, width, zoom, ...layoutState });
    }
    await page.getByText("More routes for balanced", { exact: true }).click();
    assert.equal(await page.locator("details[open] article").count(), 2);
    await page.screenshot({ path: path.join(scratch, "comparison.png"), fullPage: true });

    await page.goto(pageUrl + "?scenario=incomplete");
    const costs = page.getByRole("region", { name: "Incomplete costs" });
    const add = costs.getByRole("button", { name: "Add estimate for east-final parking" }).first();
    await add.waitFor();
    assert.equal(await costs.getByText("Known gross", { exact: true }).count(), 2);
    assert.equal(await costs.getByText("Projected net", { exact: true }).count(), 0);
    await add.click();
    await costs.waitFor({ state: "detached" });
    actions = await page.evaluate(() => window.syntheticActions);
    assert.equal(actions[0].data.line.expenseLineId, "east-parking");
    assert.equal(actions[1].data.expectedExpenseVersion, "synthetic-expenses-2");
    assert.equal(actions[1].data.idempotencyKey, "new-fixture-key");
    assert.equal(await page.evaluate(() => window.syntheticComparison.incomplete.incompleteResultIds.length), 2);
    assert.equal(await page.getByText("$700.00", { exact: true }).count() >= 1, true);

    await page.goto(pageUrl + "?scenario=partial");
    assert.match(await page.getByRole("status").innerText(), /Partial search/);
    await page.getByRole("button", { name: "Narrow search" }).click();
    assert.deepEqual(await page.evaluate(() => window.syntheticActions), [{ kind: "narrow" }]);
    assert.deepEqual(errors, []);
    const evidence = { chromium: browser.version(), measurements,
      checks: ["overlay", "keyboard", "adoption callback", "alternatives", "incomplete expense rerun", "partial search"] };
    if (process.argv[3]) fs.writeFileSync(process.argv[3], JSON.stringify(evidence, null, 2) + "\n");
    console.log(JSON.stringify({ ...evidence, scratch }));
  } finally {
    await browser.close();
  }
}

run().catch((error) => { console.error(error); process.exitCode = 1; });
