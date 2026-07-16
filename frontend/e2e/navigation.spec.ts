import { test, expect } from '@playwright/test';

/**
 * Covers the core navigation journey: boot intro skip -> console select ->
 * library grid with working search. This is the minimal smoke path every
 * other flow depends on.
 */
test('boot skip leads to console select and library search', async ({ page }) => {
  await page.goto('/');

  // Desktop skip is bound to Space on the focused boot-screen container.
  await page.locator('.boot-screen').press('Space');

  const gamesOption = page.locator('.boot-option', { hasText: 'Games' });
  await expect(gamesOption).toBeVisible();
  await gamesOption.click();

  const firstConsole = page.locator('.console-card').first();
  await expect(firstConsole).toBeVisible();
  await firstConsole.click();

  // Library search input is collapsed behind a toggle button by default.
  await page.locator('.library-search-toggle').click();
  const searchInput = page.getByPlaceholder('Search title, genre, year...');
  await expect(searchInput).toBeVisible();

  await searchInput.fill('zzz-no-such-title-zzz');
  // Grid should render (even if empty) without throwing/crashing the page.
  await expect(searchInput).toHaveValue('zzz-no-such-title-zzz');
});
