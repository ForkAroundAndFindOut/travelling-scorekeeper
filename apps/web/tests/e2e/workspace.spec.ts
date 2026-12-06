import { expect, test } from '@playwright/test';

test('private workspace shell and fixture state are reachable', async ({ page, request }) => {
  const session = await request.get('/api/session');
  expect(session.ok()).toBeTruthy();
  expect(session.headers()['cache-control']).toBe('no-store');
  await page.goto('/');
  await expect(page.getByText('Travelling Scorekeeper', { exact: true })).toBeVisible();
  await expect(page.getByText('Synthetic data', { exact: true })).toBeVisible();
  const nav = page.getByRole('navigation', { name: 'Workspace' });
  await expect(nav.getByRole('button', { name: 'Discover' })).toHaveAttribute('aria-current', 'page');
  await nav.getByRole('button', { name: 'My routes' }).click();
  await expect(nav.getByRole('button', { name: 'My routes' })).toHaveAttribute('aria-current', 'page');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    await page.evaluate(() => window.innerWidth),
  );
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
  await page.getByText(/^Filter games/).click();
  await page.getByRole('combobox', { name: 'Sport', exact: true }).selectOption('basketball');
  const completed = page.waitForResponse(async response =>
    response.url().includes('/api/optimization/jobs/') && response.ok() &&
    (await response.json()).status === 'completed',
  );
  await page.getByRole('button', { name: 'Explore route options', exact: true }).click();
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
  await page.getByRole('button', { name: 'Save route', exact: true }).click();
  await expect(page.getByRole('button', { name: new RegExp(title) })).toBeVisible();
  await page.reload();
  await page.getByRole('navigation', { name: 'Workspace' }).getByRole('button', { name: 'My routes' }).click();
  await page.getByRole('button', { name: new RegExp(title) }).click();
  await expect(page.getByRole('textbox', { name: 'Route name' })).toHaveValue(title);
  await page.getByRole('button', { name: 'Review and export', exact: true }).click();
  await expect(page.getByRole('dialog', { name: 'Review and export' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    await page.evaluate(() => window.innerWidth),
  );
});
