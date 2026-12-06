import { expect, type Page } from '@playwright/test';

export async function openWorkspaceView(page: Page, view: 'Discover' | 'My routes' | 'Compare' | 'Compensation') {
  const menu = page.getByRole('button', { name: 'Menu', exact: true });
  if (await menu.getAttribute('aria-expanded') === 'false') await menu.click();
  await page.getByRole('navigation', { name: 'Workspace' }).getByRole('button', { name: view, exact: true }).click();
}

export async function jumpToStep(page: Page, step: 'Starting point' | 'Leagues & dates' | 'Find games' | 'Manage route') {
  const target = page.getByRole('navigation', { name: 'Discover steps' }).getByRole('button', { name: step });
  await target.click();
  await expect(target).toHaveAttribute('aria-current', 'step');
}

export async function openSection(page: Page, name: string | RegExp) {
  const summary = page.locator('summary').filter({ hasText: name }).filter({ visible: true });
  if (!await summary.evaluate(element => element.parentElement?.hasAttribute('open'))) await summary.click();
}
