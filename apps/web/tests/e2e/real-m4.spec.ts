import { readFileSync, writeFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';
import { jumpToStep, openSection, openWorkspaceView } from './navigation';

test('real cohort discovery, route comparison, and saved itinerary reflow', async ({ page }, info) => {
  const tokenPath = process.env.SCOREKEEPER_M4_SESSION_FILE;
  const proofPath = process.env.SCOREKEEPER_M4_PROOF;
  test.skip(!tokenPath || !proofPath, 'Requires the joined real-data evaluation instance and evidence');
  const token = readFileSync(tokenPath!, 'utf8').trim();
  const proof = JSON.parse(readFileSync(proofPath!, 'utf8'));
  test.setTimeout(120_000);
  await page.goto('/');
  const credential = page.getByLabel('Access token', { exact: true });
  await credential.fill(token);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Build your route', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Drop a map pin', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Discovery map' })).toBeVisible();
  if (process.env.SCOREKEEPER_M4_REQUIRE_ONLINE_BASEMAP === '1') {
    await expect(page.getByRole('link', { name: /OpenStreetMap contributors/ })).toBeVisible({ timeout: 15_000 });
  }
  await page.getByRole('button', { name: 'Cancel map pin', exact: true }).click();
  await openSection(page, /^Saved origins$/);
  await page.getByRole('button', { name: 'Use M4 Raleigh origin' }).first().click();
  await expect(page.getByText('Saved pins · 2', { exact: true })).toBeVisible();
  await jumpToStep(page, 'Leagues & dates');
  await openSection(page, /^Trip settings$/);
  await page.getByLabel('Earliest departure', { exact: true }).fill('2026-12-04T08:00');
  await page.getByLabel('Latest completion', { exact: true }).fill('2026-12-06T22:00');
  await openSection(page, /^More filters$/);
  await page.getByRole('combobox', { name: 'Sport', exact: true }).selectOption('basketball');
  const basketball = page.getByRole('checkbox', { name: "NCAA Division I men's basketball", exact: true });
  await basketball.check();
  await page.getByRole('combobox', { name: 'Team', exact: true }).selectOption(proof.checks.P4.teamId);
  await jumpToStep(page, 'Find games');
  const area = page.getByRole('region', { name: 'Events in this area' });
  await expect(area.getByRole('button', { name: /Harvard.*Duke/ }).first()).toBeVisible();
  await area.getByRole('button', { name: /Harvard.*Duke/ }).first().click();
  const details = page.getByRole('dialog');
  await expect(details.getByText(/Cameron Indoor Stadium/).first()).toBeVisible();
  if (proof.checks.P13) await details.getByRole('button', { name: 'Mark required', exact: true }).click();
  await page.screenshot({ path: info.outputPath('real-discovery.png'), fullPage: true });
  await details.getByRole('button', { name: 'Close details', exact: true }).click();
  await page.getByRole('button', { name: 'Map', exact: true }).click();
  await page.getByRole('button', { name: 'Zoom out', exact: true }).click();
  await jumpToStep(page, 'Starting point');
  await expect(page.getByLabel('Active starting point', { exact: true })).toContainText('M4 Raleigh origin');
  if (info.project.name === 'desktop') {
    await page.evaluate(() => { document.body.style.zoom = '2'; });
    const nav = page.getByRole('navigation', { name: 'Workspace' });
    const menu = page.getByRole('button', { name: 'Menu', exact: true });
    if (await menu.getAttribute('aria-expanded') === 'false') await menu.click();
    await nav.getByRole('button', { name: 'Discover', exact: true }).focus();
    await page.keyboard.press('Tab');
    await expect(nav.getByRole('button', { name: 'My routes', exact: true })).toBeFocused();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
      await page.evaluate(() => window.innerWidth),
    );
    await page.screenshot({ path: info.outputPath('real-discovery-200-percent.png'), fullPage: true });
    await page.evaluate(() => { document.body.style.zoom = ''; });
  }
  if (!proof.checks.P13) return;
  await jumpToStep(page, 'Leagues & dates');
  await openSection(page, /^More filters$/);
  await page.getByRole('combobox', { name: 'Team', exact: true }).selectOption('');
  await basketball.uncheck();
  await page.getByRole('combobox', { name: 'Sport', exact: true }).selectOption('football');
  await jumpToStep(page, 'Find games');
  const arlington = area.getByRole('button', { name: /Texas Tech.*Utah/ }).first();
  let longitudeSpan = 0;
  for (let zoom = 0; zoom < 8 && !await arlington.isVisible(); zoom++) {
    await page.getByRole('button', { name: 'Map', exact: true }).click();
    const widerViewport = page.waitForResponse(response => {
      const url = new URL(response.url());
      const bbox = url.searchParams.get('bbox');
      if (!url.pathname.endsWith('/api/events') || !bbox || url.searchParams.get('sportId') !== 'football' ||
        !response.ok()) return false;
      const [west, , east] = bbox.split(',').map(Number);
      const span = east >= west ? east - west : 360 + east - west;
      if (span <= longitudeSpan) return false;
      longitudeSpan = span;
      return true;
    });
    await page.getByRole('button', { name: 'Zoom out', exact: true }).click();
    await widerViewport;
    await page.getByRole('button', { name: 'List', exact: true }).click();
    await expect(area.locator('[aria-busy="false"]')).toBeVisible();
  }
  await arlington.click();
  await expect(details.getByText(/AT&T Stadium/).first()).toBeVisible();
  expect(proof.checks.P5.outsideRoadStatus).toBe('out_of_coverage');
  await page.screenshot({ path: info.outputPath('real-discovery-arlington.png'), fullPage: true });
  await details.getByRole('button', { name: 'Close details', exact: true }).click();
  await page.getByRole('button', { name: 'Map', exact: true }).click();
  await page.getByRole('button', { name: 'Back to origin', exact: true }).click();
  await page.getByRole('button', { name: 'List', exact: true }).click();
  await page.getByRole('button', { name: 'Clear map area', exact: true }).click();
  await jumpToStep(page, 'Leagues & dates');
  await openSection(page, /^More filters$/);
  await page.getByRole('combobox', { name: 'Sport', exact: true }).selectOption('');
  const completed = page.waitForResponse(async response =>
    response.url().includes('/api/optimization/jobs/') && response.ok() &&
    (await response.json()).status === 'completed',
  );
  await page.getByRole('button', { name: 'Explore route options', exact: true }).click();
  const comparison = await (await completed).json();
  expect(comparison.results.length).toBeGreaterThanOrEqual(3);
  const showRoute = page.getByRole('button', { name: 'Show route on map', exact: true }).first();
  await showRoute.click();
  await expect(showRoute).toHaveAttribute('aria-pressed', 'true');
  const map = page.getByRole('region', { name: 'Discovery map' });
  await expect(map).toBeFocused();
  await expect(map).toBeInViewport({ ratio: 0.5 });
  await page.screenshot({ path: info.outputPath('real-comparison.png'), fullPage: true });
  if (info.project.name === 'desktop') {
    await page.evaluate(() => { document.body.style.zoom = '2'; });
    await showRoute.focus();
    await expect(showRoute).toBeFocused();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
      await page.evaluate(() => window.innerWidth),
    );
    await page.screenshot({ path: info.outputPath('real-comparison-200-percent.png'), fullPage: true });
    await page.evaluate(() => { document.body.style.zoom = ''; });
  }
  await page.getByRole('button', { name: 'Search settings', exact: true }).click();
  await openSection(page, /^Trip settings$/);
  const latest = page.getByLabel('Latest completion', { exact: true });
  const previousSearch = page.getByText(/^Previous search\. Trip settings/);
  await latest.fill('2026-12-04T22:00');
  await expect(previousSearch).toBeVisible();
  await expect(page.getByRole('button', { name: 'Use this route', exact: true }).first()).toBeDisabled();
  await latest.fill('2026-12-06T22:00');
  await expect(previousSearch).toHaveCount(0);
  await page.getByRole('button', { name: 'Use this route', exact: true }).first().click();
  const adoptedResponse = page.waitForResponse(response => response.request().method() === 'POST' &&
    response.url().endsWith('/api/itineraries/adopt') && response.ok());
  await page.getByRole('button', { name: 'Adopt suggestion', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Edit route', exact: true })).toBeVisible();
  const adopted = await (await adoptedResponse).json();
  const draftApi = `/api/itineraries/${adopted.id}`;
  const adoptedRevision = `${draftApi}/revisions/${adopted.version}`;
  const readAssessment = async () => {
    const response = await page.request.get(adoptedRevision);
    expect(response.ok()).toBeTruthy();
    return response.json();
  };
  await expect.poll(async () => (await readAssessment()).assessment.status).toBe('complete');
  const reviewTrigger = page.getByRole('button', { name: 'Review and export', exact: true });
  const review = page.getByRole('dialog', { name: 'Review and export', exact: true });
  const revisionPicker = review.getByRole('combobox', { name: 'Revision', exact: true });
  await reviewTrigger.click();
  const selectedAssessment = page.waitForResponse(response => response.request().method() === 'GET' &&
    response.url().endsWith(adoptedRevision) && response.ok());
  await revisionPicker.selectOption(String(adopted.version));
  const initialAssessment = await (await selectedAssessment).json();
  const downloadHtml = review.getByRole('button', { name: 'Download printable HTML', exact: true });
  await expect(downloadHtml).toBeEnabled();

  const validation = await page.request.post(`${draftApi}/validate`, {
    data: { expectedDraftVersion: adopted.version },
  });
  expect(validation.status()).toBe(202);
  const { generation } = await validation.json();
  expect(generation).toBeGreaterThan(initialAssessment.assessmentGeneration);
  await expect.poll(async () => {
    const current = await readAssessment();
    return current.assessment.status === 'complete' && current.assessmentGeneration === generation &&
      current.reviewToken !== initialAssessment.reviewToken;
  }).toBe(true);
  const staleExport = page.waitForResponse(response =>
    new URL(response.url()).pathname === `${draftApi}/export` && response.status() === 409);
  await downloadHtml.click();
  expect((await (await staleExport).json()).code).toBe('EXPORT_REVIEW_CHANGED');
  await expect(review.getByRole('alert')).toHaveText('The assessment changed. Select and review a revision again.');
  await expect(revisionPicker).toHaveValue('');
  await expect(downloadHtml).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('real-export-assessment-conflict.png'), fullPage: true });
  await revisionPicker.selectOption(String(adopted.version));
  await expect(downloadHtml).toBeEnabled();
  const refreshedDownload = page.waitForEvent('download');
  await downloadHtml.click();
  expect((await refreshedDownload).suggestedFilename()).toBe(`itinerary-r${adopted.version}.html`);
  await page.keyboard.press('Escape');

  await openWorkspaceView(page, 'My routes');
  const library = page.getByRole('complementary', { name: 'My routes' });
  const retained = library.getByRole('button', { name: /M4 updated evaluation route/ }).first();
  const more = library.getByRole('button', { name: 'More routes', exact: true });
  const items = library.getByRole('listitem');
  await expect(items.first()).toBeVisible();
  while (!await retained.isVisible() && await more.isVisible()) {
    const count = await items.count();
    await more.click();
    await expect.poll(() => items.count()).toBeGreaterThan(count);
  }
  await retained.click();
  await expect(page.getByRole('textbox', { name: 'Route name' })).toHaveValue('M4 updated evaluation route');
  await reviewTrigger.click();
  await expect(review).toBeVisible();
  await review.locator('select').selectOption(String(proof.checks.P13.exportedRevision));
  const download = page.waitForEvent('download');
  await review.getByRole('button', { name: 'Download printable HTML', exact: true }).click();
  expect((await download).suggestedFilename()).toContain('.html');
  await page.screenshot({ path: info.outputPath('real-review.png'), fullPage: true });
  if (info.project.name === 'desktop') await page.evaluate(() => { document.body.style.zoom = '2'; });
  await review.getByRole('button', { name: 'Download printable HTML', exact: true }).focus();
  await expect(review.getByRole('button', { name: 'Download printable HTML', exact: true })).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    await page.evaluate(() => window.innerWidth),
  );
  await page.evaluate(() => { document.body.style.zoom = ''; });
  await page.keyboard.press('Escape');
  await expect(review).not.toBeVisible();
  await expect(reviewTrigger).toBeFocused();
  await openWorkspaceView(page, 'Compare');
  await latest.fill('2026-12-04T22:00');
  await expect(previousSearch).toBeVisible();
  const regenerated = page.waitForResponse(response => response.request().method() === 'POST' &&
    response.url().endsWith('/api/optimization/jobs') && response.status() === 202);
  await page.getByRole('button', { name: 'Generate updated options', exact: true }).click();
  expect((await regenerated).request().postDataJSON().input.availability.untilUtc).toBe('2026-12-05T03:00:00.000Z');
  await expect(previousSearch).toHaveCount(0);

  await openWorkspaceView(page, 'Discover');
  await jumpToStep(page, 'Leagues & dates');
  await openSection(page, /^Trip settings$/);
  await latest.fill('2026-12-06T22:00');
  await jumpToStep(page, 'Find games');
  await page.getByRole('button', { name: 'List', exact: true }).click();
  const manualProof = await page.request.get(`/api/itineraries/${proof.checks.P9.draftId}`);
  expect(manualProof.ok()).toBeTruthy();
  const expectedFinalId = (await manualProof.json()).plan.selections.finalRef.eventId;
  await area.getByRole('button', { name: /Butler.*North Carolina/ }).first().click();
  await expect(details.getByRole('heading', { name: /Butler.*North Carolina/ })).toBeVisible();
  await details.getByRole('button', { name: 'Set as final', exact: true }).click();
  await details.getByRole('button', { name: 'Close details', exact: true }).click();
  const terminalQueued = page.waitForResponse(response => response.request().method() === 'POST' &&
    response.url().endsWith('/api/optimization/jobs') && response.status() === 202);
  await page.getByRole('button', { name: 'Explore route options', exact: true }).click();
  const terminalResponse = await terminalQueued;
  const finalRef = terminalResponse.request().postDataJSON().input.selections.finalRef;
  expect(finalRef.eventId).toBe(expectedFinalId);
  const terminalId = (await terminalResponse.json()).id;
  let terminalResults: { id: string; orderedRefs: { eventId: string }[] }[] = [];
  await expect.poll(async () => {
    const response = await page.request.get(`/api/optimization/jobs/${terminalId}`);
    expect(response.ok()).toBeTruthy();
    const result = await response.json();
    terminalResults = result.results;
    return result.status;
  }, { timeout: 25_000 }).toBe('completed');
  expect(terminalResults.length).toBeGreaterThan(0);
  expect(terminalResults.every(result => result.orderedRefs.at(-1)?.eventId === expectedFinalId)).toBeTruthy();
  await expect(page.getByRole('button', { name: 'Use this route', exact: true }).first()).toBeEnabled();
  await page.screenshot({ path: info.outputPath('real-terminal-comparison.png'), fullPage: true });
  writeFileSync(info.outputPath('real-terminal-and-export-proof.json'), JSON.stringify({
    finalEventId: expectedFinalId, terminalJobId: terminalId, terminalResultIds: terminalResults.map(result => result.id),
    exportDraftId: adopted.id, exportRevision: adopted.version, assessmentGenerations: [initialAssessment.assessmentGeneration, generation],
    obsoleteReviewRejected: true, refreshedExportDownloaded: true,
  }, null, 2) + '\n');
});
