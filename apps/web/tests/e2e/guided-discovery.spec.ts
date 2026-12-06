import { expect, test } from '@playwright/test';
import { jumpToStep, openSection, openWorkspaceView } from './navigation';

const fixturePoint = { latitude: 35.78, longitude: -78.64 };
const fixtureLeagues = ['synthetic-basketball', 'synthetic-football'];

test('denied device location leaves manual, map pin and saved starting points usable', async ({ page, request }, info) => {
  test.skip(!process.env.SCOREKEEPER_TEST_BASE_URL, 'Requires the joined fixture API and database');
  expect((await (await request.get('/api/session')).json()).mode).toBe('fixture');
  await page.addInitScript(() => {
    navigator.geolocation.getCurrentPosition = (_success, failure) => {
      failure?.({ code: 1, message: 'Permission denied', PERMISSION_DENIED: 1, POSITION_UNAVAILABLE: 2, TIMEOUT: 3 });
    };
  });
  await page.goto('/');
  const active = page.getByLabel('Active starting point', { exact: true });
  await expect(active).toContainText('Synthetic Raleigh origin');
  await page.getByRole('button', { name: 'Use my location', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('Location permission was denied');
  await expect(active).toContainText('Synthetic Raleigh origin');
  await expect(page.getByLabel('City or address', { exact: true })).toBeVisible();
  await page.screenshot({ path: info.outputPath('origin-denied.png'), scale: 'css' });

  await openSection(page, /^Coordinates and time zone$/);
  await page.getByLabel('Latitude', { exact: true }).fill('35.79');
  await page.getByLabel('Longitude', { exact: true }).fill('-78.65');
  await page.getByLabel('IANA time zone', { exact: true }).fill('America/New_York');
  await page.getByRole('button', { name: 'Use this point', exact: true }).click();
  await expect(active).toContainText('35.7900, -78.6500');

  await page.getByRole('button', { name: 'Drop a map pin', exact: true }).click();
  const map = page.getByRole('region', { name: 'Discovery map' });
  const canvas = map.locator('canvas');
  await expect(canvas).toBeVisible();
  const pinZone = page.waitForResponse(response => response.url().endsWith('/api/origins/resolve-zone') && response.ok());
  await canvas.click({ position: { x: 36, y: 58 } });
  expect(await (await pinZone).json()).toEqual(['America/New_York']);
  await expect(page.getByLabel('Latitude', { exact: true })).not.toHaveValue('35.79');
  await expect(page.getByLabel('IANA time zone', { exact: true })).toHaveValue('America/New_York');
  await page.getByRole('button', { name: 'Use this point', exact: true }).click();
  await expect(active).not.toContainText('35.7900, -78.6500');

  const savedName = `Saved origin for ${info.project.name} ${Date.now()}`;
  await openSection(page, /^Save this starting point$/);
  await page.getByRole('textbox', { name: 'Saved origin name', exact: true }).fill(savedName);
  const save = page.waitForResponse(response => response.url().endsWith('/api/origins') &&
    response.request().method() === 'POST' && response.ok());
  await page.getByRole('button', { name: 'Save location', exact: true }).click();
  const savedOrigin = await (await save).json();
  try {
    expect(savedOrigin.source).toBe('map_pin');
    await page.reload();
    await expect(active).toContainText('Synthetic Raleigh origin');
    await openSection(page, /^Saved origins$/);
    await page.getByRole('button', { name: `Use ${savedName}`, exact: true }).click();
    await expect(active).toContainText(savedName);
    await expect(active).toContainText('America/New_York');
    await page.screenshot({ path: info.outputPath('origin-saved-fallback.png'), scale: 'css' });
  } finally {
    expect((await request.delete(`/api/origins/${savedOrigin.id}`)).status()).toBe(204);
  }
});

test('device coordinates remain active with the device time zone when lookup is unresolved', async ({ page, context, request }) => {
  test.skip(!process.env.SCOREKEEPER_TEST_BASE_URL, 'Requires the joined fixture API and database');
  expect((await (await request.get('/api/session')).json()).mode).toBe('fixture');
  await context.grantPermissions(['geolocation']);
  await context.setGeolocation({ latitude: 0, longitude: -150 });
  await page.goto('/');
  const resolvedZone = page.waitForResponse(response => response.url().endsWith('/api/origins/resolve-zone') && response.ok());
  await page.getByRole('button', { name: 'Use my location', exact: true }).click();
  expect(await (await resolvedZone).json()).toEqual([]);
  const active = page.getByLabel('Active starting point', { exact: true });
  await expect(active).toContainText('My location');
  await expect(active).toContainText('0.0000, -150.0000');
  const browserZone = await page.evaluate(() => Intl.DateTimeFormat().resolvedOptions().timeZone);
  await expect(active).toContainText(browserZone);
  await expect(page.getByRole('status').filter({ hasText: 'Using your device time zone' })).toBeVisible();
  await expect(page.getByLabel('IANA time zone', { exact: true })).toBeVisible();
});

test('guided Discover retains the List and Map route and bookmarks through settings and navigation', async ({ page, request, context }, info) => {
  test.skip(!process.env.SCOREKEEPER_TEST_BASE_URL, 'Requires the joined fixture API and database');
  test.setTimeout(60_000);
  expect((await (await request.get('/api/session')).json()).mode).toBe('fixture');
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  await context.grantPermissions(['geolocation']);
  await context.setGeolocation(fixturePoint);
  await page.goto('/');
  const locate = page.getByRole('button', { name: 'Use my location', exact: true });
  await expect(locate).toBeInViewport();
  const resolvedZone = page.waitForResponse(response => response.url().endsWith('/api/origins/resolve-zone') && response.ok());
  await locate.click();
  const zone = await resolvedZone;
  expect(zone.request().postDataJSON()).toEqual(fixturePoint);
  expect(await zone.json()).toEqual(['America/New_York']);
  const active = page.getByLabel('Active starting point', { exact: true });
  await expect(active).toContainText('My location');
  await expect(active).toContainText('America/New_York · 35.7800, -78.6400');
  await page.screenshot({ path: info.outputPath('starting-point.png'), scale: 'css' });

  await jumpToStep(page, 'Manage route');
  const route = page.getByRole('region', { name: 'Current route' });
  await expect(route).toBeVisible();
  await jumpToStep(page, 'Leagues & dates');
  for (const league of fixtureLeagues) await page.getByRole('checkbox', { name: league, exact: true }).check();
  await page.getByLabel('First game date', { exact: true }).fill('2026-12-05');
  await page.getByLabel('Last game date', { exact: true }).fill('2026-12-06');
  const events = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname.endsWith('/api/events') && url.searchParams.getAll('leagueIds').length === 2 && response.ok();
  });
  await jumpToStep(page, 'Find games');
  const eventQuery = new URL((await events).url()).searchParams;
  expect(eventQuery.getAll('leagueIds')).toEqual(fixtureLeagues);
  expect(eventQuery.get('localDateFrom')).toBe('2026-12-05');
  expect(eventQuery.get('localDateThrough')).toBe('2026-12-06');
  await info.attach('discovery-query', { body: eventQuery.toString(), contentType: 'text/plain' });

  const listGame = 'Synthetic West Game';
  const bookmarkedGame = info.project.name === 'desktop' ? listGame : 'Synthetic North Game';
  const mapGame = 'Synthetic Raleigh Football';
  const results = page.getByRole('region', { name: 'Events in this area' });
  await expect(results.getByRole('heading', { name: /Location unresolved/ })).toBeVisible();
  await expect(results.getByRole('button', { name: 'Synthetic Unlocated Game', exact: true })).toBeVisible();
  const listRow = results.getByRole('listitem').filter({ has: page.getByRole('button', { name: listGame, exact: true }) });
  await listRow.getByRole('button', { name: 'Add to route', exact: true }).click();
  await expect(listRow.getByRole('button', { name: 'Added to route', exact: true })).toBeDisabled();
  if (info.project.name === 'mobile') {
    await expect(route).toHaveCount(0);
    await page.evaluate(() => scrollTo(0, document.documentElement.scrollHeight));
    await expect.poll(() => page.evaluate(() => scrollY)).toBeGreaterThan(100);
    const menu = page.getByRole('button', { name: 'Menu', exact: true });
    await expect(menu).toBeInViewport();
  } else {
    await expect(route).toBeVisible();
  }
  await listRow.scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('discover-list.png'), scale: 'css' });

  await page.getByRole('button', { name: 'Map', exact: true }).click();
  const map = page.getByRole('region', { name: 'Discovery map' });
  await map.getByRole('button', { name: /^Synthetic Raleigh Field, 1 matching event/ }).click({ timeout: 15_000 });
  await page.getByRole('dialog').getByRole('button', { name: mapGame, exact: true }).click();
  const details = page.getByRole('dialog', { name: mapGame, exact: true });
  await expect(details.getByRole('button', { name: 'Save event bookmark', exact: true })).toBeVisible();
  await expect(details.getByRole('link', { name: 'Directions', exact: true })).toBeVisible();
  for (const action of ['Work status', 'Mark required', 'Mark preferred', 'Mark excluded', 'Set as final', 'Enter parking estimate']) {
    await expect(details.getByRole('button', { name: action, exact: true })).toBeVisible();
  }
  await page.screenshot({ path: info.outputPath('discover-map-game.png'), scale: 'css' });
  await details.getByRole('button', { name: 'Add to route', exact: true }).click();
  await expect(details).toHaveCount(0);
  await expect(map.getByRole('button', { name: /^Synthetic Raleigh Field, 1 matching event, On route/ })).toBeVisible();

  await page.getByRole('button', { name: 'List', exact: true }).click();
  const mapGameRow = results.getByRole('listitem').filter({ has: page.getByRole('button', { name: mapGame, exact: true }) });
  await expect(mapGameRow.getByRole('button', { name: 'Added to route', exact: true })).toBeDisabled();
  await page.getByRole('button', { name: 'Clear map area', exact: true }).click();
  // Each viewport bookmarks a different event because the fixture owner is shared.
  await results.getByRole('button', { name: bookmarkedGame, exact: true }).click();
  const listDetails = page.getByRole('dialog', { name: bookmarkedGame, exact: true });
  const note = `${info.project.name} browser fixture bookmark`;
  await listDetails.getByLabel('Bookmark note', { exact: true }).fill(note);
  const savedPin = page.waitForResponse(response => response.url().endsWith('/api/pins') &&
    response.request().method() === 'POST' && response.ok());
  await listDetails.getByRole('button', { name: 'Save event bookmark', exact: true }).click();
  const { id: pinId } = await (await savedPin).json();
  try {
    await expect(listDetails.getByRole('button', { name: 'Remove event bookmark', exact: true })).toBeVisible();
    await listDetails.getByRole('button', { name: 'Close details', exact: true }).click();
    await jumpToStep(page, 'Manage route');
    await expect(route.getByText('Route fits your availability', { exact: true })).toBeVisible();
    const stops = route.locator('.rb-stop-title strong');
    await expect(stops).toHaveText([mapGame, listGame]);
    const automaticRefs = await route.locator('[data-stop-key]').evaluateAll(rows => rows.map(row => row.getAttribute('data-stop-key')));
    await jumpToStep(page, 'Leagues & dates');
    const automaticRecheck = page.waitForResponse(response => response.url().endsWith('/api/route-builder/preview') && response.ok());
    await page.getByLabel('Last game date', { exact: true }).fill('2026-12-05');
    const autoInput = (await automaticRecheck).request().postDataJSON();
    expect(autoInput.optimize).toBe(false);
    expect(autoInput.input.orderedRefs.map((ref: { eventId: string, sessionId?: string }) =>
      JSON.stringify([ref.eventId, ref.sessionId ?? null]))).toEqual(automaticRefs);
    await jumpToStep(page, 'Manage route');
    await expect(stops).toHaveText([mapGame, listGame]);
    const manualRecheck = page.waitForResponse(response => response.url().endsWith('/api/route-builder/preview') && response.ok());
    await route.getByRole('button', { name: `Move ${listGame} up`, exact: true }).click();
    const manualRefs = (await manualRecheck).request().postDataJSON().input.orderedRefs;
    expect(manualRefs).toEqual([...autoInput.input.orderedRefs].reverse());
    await expect(route.getByText(/^Manual order/)).toBeVisible();
    await expect(route.getByText(/^Scheduling conflict/)).toBeVisible();
    await expect(stops).toHaveText([listGame, mapGame]);
    await page.screenshot({ path: info.outputPath('manual-order-conflict.png'), scale: 'css' });

    await jumpToStep(page, 'Leagues & dates');
    await page.getByRole('checkbox', { name: 'synthetic-football', exact: true }).uncheck();
    await openSection(page, /^Trip settings$/);
    await openSection(page, /^Travel rules$/);
    const revalidated = page.waitForResponse(response => response.url().endsWith('/api/route-builder/preview') && response.ok()
      && response.request().postDataJSON().input.availability.untilUtc === '2026-12-05T20:00:00.000Z');
    await page.getByLabel('Latest completion', { exact: true }).fill('2026-12-05T15:00');
    const validation = await revalidated;
    expect(validation.request().postDataJSON().optimize).toBe(false);
    expect(validation.request().postDataJSON().input.orderedRefs).toEqual(manualRefs);
    const conflict = await validation.json();
    expect(conflict.status).toBe('infeasible');
    expect(conflict.orderedRefs).toHaveLength(2);
    await info.attach('route-revalidation', {
      body: JSON.stringify({ automaticRecheck: autoInput, manualRecheck: validation.request().postDataJSON(), response: conflict }, null, 2),
      contentType: 'application/json',
    });

    await jumpToStep(page, 'Find games');
    await expect(results.getByRole('button', { name: mapGame, exact: true })).toHaveCount(0);
    await jumpToStep(page, 'Starting point');
    await expect(active).toContainText('My location');
    await openSection(page, /^Saved pins/);
    await expect(page.getByRole('button', { name: `Open saved event · ${note}`, exact: true })).toBeVisible();
    await page.getByRole('button', { name: `Open saved event · ${note}`, exact: true }).click();
    await expect(listDetails.getByText(`Bookmark note · ${note}`, { exact: true })).toBeVisible();
    await listDetails.getByRole('button', { name: 'Close details', exact: true }).click();
    await jumpToStep(page, 'Manage route');
    await openWorkspaceView(page, 'Compensation');
    await expect(page.getByRole('heading', { name: 'Compensation', exact: true })).toBeVisible();
    await openWorkspaceView(page, 'Discover');
    await expect(page.getByRole('navigation', { name: 'Discover steps' }).getByRole('button', { name: 'Manage route' }))
      .toHaveAttribute('aria-current', 'step');
    await expect(stops).toHaveText([listGame, mapGame]);

    await jumpToStep(page, 'Leagues & dates');
    await openSection(page, /^Trip settings$/);
    await page.getByLabel('Latest completion', { exact: true }).fill('2026-12-06T22:00');
    await jumpToStep(page, 'Manage route');
    await route.getByRole('button', { name: 'Optimize order', exact: true }).click();
    await expect(route.getByText('Route fits your availability', { exact: true })).toBeVisible();
    await expect(stops).toHaveText([mapGame, listGame]);
    await route.getByRole('button', { name: 'Review & export', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'New itinerary', exact: true })).toBeVisible();
    await expect(page.getByRole('region', { name: 'Assignments' }).getByRole('listitem')).toHaveCount(2);
    await page.screenshot({ path: info.outputPath('route-review-handoff.png'), scale: 'css' });
    await page.getByRole('textbox', { name: 'Route name' }).fill('Guided fixture route ' + info.project.name + ' ' + Date.now());
    const saved = page.waitForResponse(response => response.url().endsWith('/api/itineraries')
      && response.request().method() === 'POST' && response.ok());
    await page.getByRole('button', { name: 'Save route', exact: true }).click();
    const { plan } = await (await saved).json();
    expect(plan.filters).toMatchObject({ leagueIds: ['synthetic-basketball'], localDateThrough: '2026-12-05' });
    expect(plan.orderedRefs.map((ref: { eventId: string }) => ref.eventId)).toEqual(
      autoInput.input.orderedRefs.map((ref: { eventId: string }) => ref.eventId));
    expect(errors).toEqual([]);
  } finally {
    expect((await request.delete(`/api/pins/${pinId}`)).status()).toBe(204);
  }
});
