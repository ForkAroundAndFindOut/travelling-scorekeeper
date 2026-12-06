import { readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';
import { jumpToStep, openSection, openWorkspaceView } from './navigation';

test('workspace navigation stays reachable in desktop and phone layouts', async ({ page, request }, info) => {
  const session = await request.get('/api/session');
  expect(session.ok()).toBeTruthy();
  expect(session.headers()['cache-control']).toBe('no-store');
  await page.goto('/');
  await expect(page.getByText('Travelling Scorekeeper', { exact: true })).toBeVisible();
  await expect(page.getByText('Synthetic data', { exact: true })).toBeVisible();
  const menu = page.getByRole('button', { name: 'Menu', exact: true });
  const nav = page.getByRole('navigation', { name: 'Workspace' });
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  if (info.project.name === 'desktop') {
    const main = page.getByRole('main');
    const before = await main.boundingBox();
    await menu.hover();
    await expect(menu).toHaveAttribute('aria-expanded', 'true');
    expect(await main.boundingBox()).toEqual(before);
    await page.mouse.move(450, 40);
    await expect(menu).toHaveAttribute('aria-expanded', 'false');
    await menu.focus();
    await expect(menu).toHaveAttribute('aria-expanded', 'true');
    await page.keyboard.press('Tab');
    await expect(nav.getByRole('button', { name: 'Discover', exact: true })).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(menu).toBeFocused();
    await expect(menu).toHaveAttribute('aria-expanded', 'false');
  }
  await menu.click();
  await expect(menu).toHaveAttribute('aria-expanded', 'true');
  await expect(nav.getByRole('button', { name: 'Discover' })).toHaveAttribute('aria-current', 'page');
  for (const name of ['My routes', 'Compare', 'Compensation']) {
    await expect(nav.getByRole('button', { name, exact: true })).toBeVisible();
  }
  await page.screenshot({ path: info.outputPath('workspace-menu.png'), scale: 'css' });
  await nav.getByRole('button', { name: 'My routes' }).click();
  await expect(page.getByRole('heading', { level: 1, name: 'My routes', exact: true })).toBeVisible();
  if (info.project.name === 'mobile') await menu.click();
  await expect(nav.getByRole('button', { name: 'My routes' })).toHaveAttribute('aria-current', 'page');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    await page.evaluate(() => window.innerWidth),
  );
});

test('QA discovery can add a distant game when trip filters leave no results', async ({ page }) => {
  test.skip(!process.env.SCOREKEEPER_TEST_BASE_URL, 'Requires the joined fixture catalog');
  await page.goto('/');
  await jumpToStep(page, 'Leagues & dates');
  await page.getByLabel('First game date', { exact: true }).fill('2029-01-01');
  await page.getByLabel('Last game date', { exact: true }).fill('2029-01-02');
  await jumpToStep(page, 'Find games');
  const game = page.getByRole('button', { name: 'Synthetic London Game', exact: true });
  await expect(game).toHaveCount(0);

  const search = page.waitForResponse(response => new URL(response.url()).pathname.endsWith('/api/events') && response.ok());
  const override = page.getByRole('checkbox', { name: 'Show all games (QA)' });
  await override.check();
  const query = new URL((await search).url()).searchParams;
  for (const filter of ['bbox', 'fromUtc', 'untilUtc', 'localDateFrom', 'localDateThrough']) {
    expect(query.has(filter)).toBe(false);
  }
  await page.getByRole('listitem').filter({ has: game }).getByRole('button', { name: 'Add to route', exact: true }).click();
  await override.uncheck();
  await expect(game).toHaveCount(0);
  await jumpToStep(page, 'Manage route');
  const route = page.getByRole('region', { name: 'Current route' });
  await expect(route.getByText('Synthetic London Game', { exact: true })).toBeVisible();
});

test('compare three fixture routes, adopt one, and reopen its saved revision', async ({ page, request }, info) => {
  test.skip(!process.env.SCOREKEEPER_TEST_BASE_URL, 'The joined flow requires the running fixture API, worker, and database');
  const session = await request.get('/api/session');
  expect((await session.json()).mode).toBe('fixture');
  const profilePath = '/api/finance/profiles/default';
  const current = await request.get(profilePath);
  if (current.status() === 404) {
    const created = await request.put(profilePath, { data: {
      expectedVersion: 0, terms: { work: { hourlyUsd: '60' }, travelHourlyUsd: '25' },
    } });
    expect([200, 409]).toContain(created.status());
  }
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Build your route' })).toBeVisible();
  await jumpToStep(page, 'Leagues & dates');
  const leagueIds = ['synthetic-basketball', 'synthetic-football'];
  for (const league of leagueIds) await page.getByRole('checkbox', { name: league, exact: true }).check();
  await openSection(page, /^More filters$/);
  await page.getByRole('combobox', { name: 'Sport', exact: true }).selectOption('basketball');
  await jumpToStep(page, 'Manage route');
  const submitted = page.waitForResponse(response => response.url().endsWith('/api/optimization/jobs') &&
    response.request().method() === 'POST' && response.status() === 202);
  const completed = page.waitForResponse(async response =>
    response.url().includes('/api/optimization/jobs/') && response.ok() &&
    (await response.json()).status === 'completed',
  );
  await page.getByRole('button', { name: 'Explore route options', exact: true }).click();
  const submittedInput = (await submitted).request().postDataJSON().input;
  expect(submittedInput.filters.leagueIds).toEqual(leagueIds);
  await info.attach('comparison-filters', { body: JSON.stringify(submittedInput.filters, null, 2), contentType: 'application/json' });
  const choices = page.getByRole('button', { name: 'Use this route', exact: true });
  const comparison = await (await completed).json();
  expect(new Set(comparison.results.map((route: { terminalRegion: string }) => route.terminalRegion)).size).toBe(3);
  await page.getByText('More routes for balanced', { exact: true }).click();
  await expect(page.getByText('Synthetic South Game', { exact: true }).first()).toBeVisible();
  await page.getByRole('button', { name: 'Show route on map', exact: true }).first().click();
  await expect(page.getByRole('button', { name: 'Show route on map', exact: true }).first()).toHaveAttribute('aria-pressed', 'true');
  await page.screenshot({ path: info.outputPath('comparison.png'), fullPage: true });
  await choices.first().click();
  await page.getByRole('button', { name: 'Adopt suggestion', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Edit route' })).toBeVisible();
  const title = `Fixture browser route ${info.project.name} ${Date.now()}`;
  await page.getByRole('textbox', { name: 'Route name' }).fill(title);
  const savedResponse = page.waitForResponse(response => /\/api\/itineraries\/[^/]+$/.test(response.url()) &&
    response.request().method() === 'PATCH' && response.ok());
  await page.getByRole('button', { name: 'Save route', exact: true }).click();
  const saved = await (await savedResponse).json();
  await expect.poll(async () => {
    const response = await request.get(`/api/itineraries/${saved.id}/revisions/${saved.version}`);
    return (await response.json()).assessment.status;
  }, { timeout: 20_000 }).toBe('complete');
  await expect(page.getByRole('button', { name: new RegExp(title) })).toBeVisible();
  await page.reload();
  await openWorkspaceView(page, 'My routes');
  await page.getByRole('button', { name: new RegExp(title) }).click();
  await expect(page.getByRole('textbox', { name: 'Route name' })).toHaveValue(title);
  await page.getByRole('button', { name: 'Review and export', exact: true }).click();
  const review = page.getByRole('dialog', { name: 'Review and export' });
  await review.getByRole('combobox', { name: 'Revision' }).selectOption(String(saved.version));
  for (const [label, extension, signature] of [
    ['Download CSV', 'csv', /\r?\n/],
    ['Download printable HTML', 'html', /<html/i],
    ['Download calendar', 'ics', /^BEGIN:VCALENDAR/],
  ] as const) {
    const download = page.waitForEvent('download');
    await review.getByRole('button', { name: label, exact: true }).click();
    const file = await download;
    expect(file.suggestedFilename()).toBe(`itinerary-r${saved.version}.${extension}`);
    const evidence = info.outputPath(file.suggestedFilename());
    await file.saveAs(evidence);
    expect(readFileSync(evidence, 'utf8')).toMatch(signature);
  }
  await page.screenshot({ path: info.outputPath('saved-revision-exports.png'), scale: 'css' });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    await page.evaluate(() => window.innerWidth),
  );
});
