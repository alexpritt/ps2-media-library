import { test, expect } from '@playwright/test';

async function loginAsAdminInLibrary(page: import('@playwright/test').Page) {
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.locator('.boot-option', { hasText: 'Games' }).click();
  await page.locator('.console-card').first().click();

  await page.locator('.admin-launch').click();
  await page.locator('#admin-password').fill('test-admin-password');
  await page.getByRole('button', { name: 'Log In' }).click();
  await expect(page.locator('.admin-hub-card', { hasText: 'System Manager' })).toBeVisible();

  // Close the hub overlay so the "Add Game" toolbar button (rendered outside
  // the admin overlay, only on stage === 'library') is clickable.
  await page.locator('.admin-panel .popup-close').click();
}

test('admin can create, find, and delete a game entry', async ({ page }) => {
  const title = `Playwright Test Game ${Date.now()}`;

  await loginAsAdminInLibrary(page);

  await page.getByRole('button', { name: 'Add Game' }).click();
  await expect(page.locator('#admin-item-title')).toBeVisible();

  await page.locator('#admin-item-title').fill(title);
  await page.locator('#admin-game-genres').selectOption('Action');
  await page.getByRole('button', { name: 'Create Item' }).click();

  await expect(page.locator('.admin-status')).toBeVisible();

  // Reopen the hub and go to Library Manager to find + delete the new entry.
  await page.locator('.admin-panel .popup-close').click();
  await page.locator('.admin-launch').click();
  await page.locator('.admin-hub-card', { hasText: 'Library Manager' }).click();
  await page.locator('.search-input-unified').fill(title);

  const row = page.locator('.admin-row', { hasText: title });
  await expect(row).toBeVisible();
  await row.getByRole('button', { name: 'Delete' }).click();

  await expect(page.locator('.confirm-panel')).toContainText(`Delete "${title}" from the library?`);
  await page.locator('.confirm-panel').getByRole('button', { name: 'Delete' }).click();

  await expect(page.locator('.admin-row', { hasText: title })).toHaveCount(0);
});
