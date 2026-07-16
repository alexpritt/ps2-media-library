import { test, expect } from '@playwright/test';

async function skipBootToConsole(page: import('@playwright/test').Page) {
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.locator('.boot-option', { hasText: 'Games' }).click();
  await expect(page.locator('.console-card').first()).toBeVisible();
}

test.describe('admin auth', () => {
  test('rejects an invalid password', async ({ page }) => {
    await skipBootToConsole(page);

    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('definitely-wrong-password');
    await page.getByRole('button', { name: 'Log In' }).click();

    await expect(page.locator('.admin-error')).toBeVisible();
    await expect(page.locator('.admin-error')).toContainText(/incorrect|invalid|failed/i);
  });

  test('logs in with the correct password and reveals the admin hub', async ({ page }) => {
    await skipBootToConsole(page);

    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();

    await expect(page.locator('.admin-hub-card').first()).toBeVisible();
  });
});
