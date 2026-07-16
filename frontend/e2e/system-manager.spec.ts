import { test, expect } from '@playwright/test';

async function loginAsAdmin(page: import('@playwright/test').Page) {
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.locator('.boot-option', { hasText: 'Games' }).click();
  await expect(page.locator('.console-card').first()).toBeVisible();

  await page.locator('.admin-launch').click();
  await page.locator('#admin-password').fill('test-admin-password');
  await page.getByRole('button', { name: 'Log In' }).click();
  await expect(page.locator('.admin-hub-card', { hasText: 'System Manager' })).toBeVisible();
}

test('admin can create, edit, and remove a system', async ({ page }) => {
  const systemName = `Playwright Test System ${Date.now()}`;
  const renamedSystemName = `${systemName} Renamed`;

  await loginAsAdmin(page);
  await page.locator('.admin-hub-card', { hasText: 'System Manager' }).click();
  await expect(page.locator('#new-system-name')).toBeVisible();

  await page.locator('#new-system-name').fill(systemName);
  await page.locator('.add-button').click();

  const row = page.locator('.systems-row', { hasText: systemName });
  await expect(row).toBeVisible();

  await row.locator('.edit-button').click();
  await expect(page.locator('#edit-system-name')).toHaveValue(systemName);
  await page.locator('#edit-system-name').fill(renamedSystemName);
  await page.locator('.save-button').click();

  const renamedRow = page.locator('.systems-row', { hasText: renamedSystemName });
  await expect(renamedRow).toBeVisible();

  await renamedRow.getByRole('button', { name: 'Remove' }).click();
  await expect(page.getByText(`Delete "${renamedSystemName}" from the system manager?`)).toBeVisible();
  await page.getByRole('button', { name: 'Delete' }).click();

  await expect(page.locator('.systems-row', { hasText: renamedSystemName })).toHaveCount(0);
});
