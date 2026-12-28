import { test, expect } from '@playwright/test';

async function skipBootToConsole(page: import('@playwright/test').Page) {
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.locator('.boot-option', { hasText: 'Games' }).click();
  await expect(page.locator('.console-card').first()).toBeVisible();
}

test.describe('admin auth', () => {
  test('reduced motion presents the admin header without a reveal animation', async ({ page }) => {
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await skipBootToConsole(page);
    await page.locator('.admin-launch').click();
    const header = page.locator('.admin-panel > .admin-header');
    await expect(header).toBeVisible();
    await expect(header).toHaveCSS('animation-name', 'none');
  });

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
    await expect(page.getByRole('dialog', { name: 'Admin Access' })).toBeVisible();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();

    await expect(page.locator('.admin-hub-card').first()).toBeVisible();
    await expect(page.getByRole('dialog', { name: 'Admin Hub' })).toBeVisible();
    await page.locator('.admin-hub-card', { hasText: 'System Manager' }).click();
    await expect(page.getByRole('dialog', { name: 'System Manager' })).toBeVisible();
  });

  test('shows failed price jobs and allows retry', async ({ page }) => {
    let retried = false;
    await page.route('**/api/admin/price-jobs', route => route.fulfill({
      json: [{ item_id: 7, status: retried ? 'queued' : 'failed', message: retried ? null : 'Provider unavailable.' }],
    }));
    await page.route('**/api/admin/price-jobs/7/retry', route => {
      retried = true;
      return route.fulfill({ json: { item_id: 7, status: 'queued', message: null } });
    });
    await skipBootToConsole(page);
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.getByText('Price enrichment jobs').click();
    await page.getByRole('button', { name: 'Refresh job status' }).click();
    await expect(page.getByText('Provider unavailable.', { exact: false })).toBeVisible();
    await page.getByRole('button', { name: 'Retry item 7' }).click();
    await expect(page.getByText('Item 7: queued')).toBeVisible();
  });

  test('Escape closes Fetch Tools without closing the admin hub', async ({ page }) => {
    await skipBootToConsole(page);
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-hub-card', { hasText: 'Fetch Tools' }).click();
    await expect(page.getByRole('dialog', { name: 'Fetch tools' })).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('dialog', { name: 'Fetch tools' })).toHaveCount(0);
    await expect(page.getByRole('dialog', { name: 'Admin Hub' })).toBeVisible();
  });

  test('keyboard focus stays in the active dialog and returns to its opener', async ({ page }) => {
    await skipBootToConsole(page);
    const launcher = page.locator('.admin-launch');
    await launcher.click();
    const password = page.locator('#admin-password');
    const closeAdmin = page.locator('.admin-panel .popup-close');
    await expect(password).toBeFocused();
    await page.keyboard.press('Shift+Tab');
    await expect(closeAdmin).toBeFocused();
    await page.keyboard.press('Shift+Tab');
    await expect(page.getByRole('button', { name: 'Log In' })).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(closeAdmin).toBeFocused();

    await password.fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    const fetchTools = page.locator('.admin-hub-card', { hasText: 'Fetch Tools' });
    await expect(fetchTools).toBeVisible();
    await fetchTools.click();
    const toolsDialog = page.getByRole('dialog', { name: 'Fetch tools' });
    await expect(toolsDialog.locator('.popup-close')).toBeFocused();
    await page.keyboard.press('Shift+Tab');
    await expect.poll(() => toolsDialog.evaluate(element => element.contains(document.activeElement))).toBe(true);
    await page.keyboard.press('Tab');
    await expect(toolsDialog.locator('.popup-close')).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(toolsDialog).toHaveCount(0);
    await expect(fetchTools).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('dialog', { name: 'Admin Hub' })).toHaveCount(0);
    await expect(launcher).toBeFocused();
  });

  test('Fetch Tools controls fit on mobile and desktop', async ({ page }) => {
    await skipBootToConsole(page);
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-hub-card', { hasText: 'Fetch Tools' }).click();
    const panel = page.locator('.fetch-tools-panel');
    for (const width of [390, 1280]) {
      await page.setViewportSize({ width, height: 844 });
      await expect.poll(() => panel.evaluate(element => {
        const bounds = element.getBoundingClientRect();
        return bounds.left >= 0 && bounds.right <= window.innerWidth
          && element.scrollWidth <= element.clientWidth;
      })).toBe(true);
      for (const title of ['Game Art', 'Album Price']) {
        const row = panel.locator('.fetch-tool-row', { hasText: title });
        await row.scrollIntoViewIfNeeded();
        await expect(row.getByRole('button', { name: 'Fetch Empty Only' })).toBeInViewport();
        await expect(row.getByRole('button', { name: 'Re-fetch All' })).toBeInViewport();
      }
    }
  });
});
