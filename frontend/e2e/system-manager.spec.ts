import { test, expect } from '@playwright/test';
import { mockSyncedWishlists } from './mock-synced-wishlists';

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
  await expect(page.locator('#new-system-name')).toBeFocused();

  await page.locator('#new-system-name').fill(systemName);
  await page.locator('.add-button').click();
  await expect(page.locator('#new-system-name')).toBeFocused();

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

for (const failure of ['http', 'invalid'] as const) {
  test(`system-list ${failure} errors show a warning and block edits until retry`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    let failed = false;
    await page.route('**/api/systems', route => {
      if (route.request().method() === 'GET' && !failed) {
        failed = true;
        return route.fulfill(failure === 'http' ? { status: 503 } : { json: [{ id: 'invalid' }] });
      }
      return route.continue();
    });
    await loginAsAdmin(page);
    await expect(page.locator('.console-systems-alert')).toContainText('displayed list may be outdated');
    const warning = await page.locator('.console-systems-alert').boundingBox();
    expect(warning).not.toBeNull();
    expect(warning!.x).toBeGreaterThanOrEqual(0);
    expect(warning!.x + warning!.width).toBeLessThanOrEqual(390);
    expect(warning!.y + warning!.height).toBeLessThanOrEqual(844);
    await page.locator('.admin-hub-card', { hasText: 'System Manager' }).click();
    const alert = page.locator('.systems-layout [role="alert"]');
    await expect(alert).toContainText('changes are blocked');
    await expect(page.locator('.add-button')).toBeDisabled();
    await expect(page.locator('.systems-row .edit-button').first()).toBeDisabled();
    await page.locator('#new-system-name').fill('Retained Draft');
    await alert.getByRole('button', { name: 'Retry systems' }).click();
    await expect(alert).toHaveCount(0);
    await expect(page.locator('.add-button')).toBeEnabled();
    await expect(page.locator('#new-system-name')).toHaveValue('Retained Draft');
  });
}

test('a failed system refresh retains the last verified list until retry', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  let failRefresh = false;
  await page.route('**/api/systems', route => {
    if (route.request().method() === 'GET' && failRefresh) return route.fulfill({ status: 503 });
    return route.continue();
  });
  try {
    await loginAsAdmin(page);
    await page.locator('.admin-hub-card', { hasText: 'System Manager' }).click();
    await expect(page.locator('.systems-row', { hasText: 'PlayStation 2' })).toBeVisible();
    failRefresh = true;
    await page.locator('#new-system-name').fill('Refresh Failure System');
    await page.locator('.add-button').click();
    const alert = page.locator('.systems-layout [role="alert"]');
    await expect(alert).toContainText('changes are blocked');
    await expect(page.locator('.systems-row', { hasText: 'PlayStation 2' })).toBeVisible();
    await expect(page.locator('.systems-row', { hasText: 'Refresh Failure System' })).toHaveCount(0);
    failRefresh = false;
    await alert.getByRole('button', { name: 'Retry systems' }).click();
    await expect(page.locator('.systems-row', { hasText: 'Refresh Failure System' })).toBeVisible();
  } finally {
    await page.request.delete('/api/systems/refresh-failure-system', { headers });
  }
});

test('a late system response cannot replace a newer refresh', async ({ page, context }) => {
  await mockSyncedWishlists(context);
  const wanted = { wishlistId: 'stale-load', wishlistKind: 'console', id: 'wanted', name: 'Wanted', shortName: 'WNT', logo: 'WNT' };
  await page.addInitScript(item => localStorage.setItem('ps2-console-wishlist', JSON.stringify([item])), wanted);
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  let requests = 0;
  let firstFinished = false;
  await page.route('**/api/systems', async route => {
    requests += 1;
    const first = requests === 1;
    if (first) await gate;
    const name = first ? 'Stale System' : 'Current System';
    await route.fulfill({ json: [{ id: 'current', name, shortName: 'SYS', logo: 'SYS', logoImage: null }] });
    if (first) firstFinished = true;
  });
  await page.route('**/api/wishlist/transfers/console', route => route.fulfill({ json: { id: 'wanted' } }));
  try {
    await page.goto('/', { waitUntil: 'domcontentloaded' });
    await expect.poll(() => requests).toBe(1);
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-panel .popup-close').click();
    await page.getByRole('button', { name: 'Show Console Wish List' }).click();
    await page.getByRole('button', { name: 'Select Wanted' }).click();
    await page.locator('.details-screen').getByRole('button', { name: 'Add to Library' }).click();
    await expect.poll(() => requests).toBe(2);
    release();
    await expect.poll(() => firstFinished).toBe(true);
    await page.getByRole('button', { name: 'Show Console Library' }).click();
    await expect(page.getByRole('button', { name: 'Select Current System' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Select Stale System' })).toHaveCount(0);
  } finally {
    release();
  }
});

test('removing a system explains and preserves its games until the name is re-added', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const system = await page.request.post('/api/systems', { headers, data: {
    id: 'removal-platform', name: 'Removal Platform', shortName: 'REM',
  } });
  expect(system.ok()).toBeTruthy();
  const game = await page.request.post('/api/media', { headers, data: {
    title: 'Preserved Owned Game', category: 'Games', platform: 'Removal Platform',
    genre: 'Action', price_data_json: '{"price":10}',
  } });
  expect(game.ok()).toBeTruthy();
  const gameId = (await game.json()).id;
  const wishlist = await page.request.post('/api/wishlist/games/remove-system-test', { headers, data: {
    title: 'Preserved Wanted Game', category: 'Games', platform: 'Removal Platform', genre: 'Action',
  } });
  expect(wishlist.ok()).toBeTruthy();
  try {
    const wishlistLoaded = page.waitForResponse('**/api/wishlist/games');
    await loginAsAdmin(page);
    await wishlistLoaded;
    await page.locator('.admin-hub-card', { hasText: 'System Manager' }).click();
    await page.locator('.systems-row', { hasText: 'Removal Platform' }).getByRole('button', { name: 'Remove' }).click();
    const confirmation = page.locator('.confirm-panel');
    await expect(confirmation).toContainText('Its games and wish-list entries will remain stored');
    await expect(confirmation).toContainText("won't appear in the console view until a system with the same name is added again");
    await expect(confirmation).toContainText("The system's customizations won't be restored");
    await confirmation.getByRole('button', { name: 'Delete' }).click();
    await expect(page.locator('.systems-row', { hasText: 'Removal Platform' })).toHaveCount(0);
    await expect(page.locator('.console-card', { hasText: 'Removal Platform' })).toHaveCount(0);
    expect((await (await page.request.get(`/api/media/${gameId}`)).json()).platform).toBe('Removal Platform');
    expect((await (await page.request.get('/api/wishlist/games')).json())
      .find((item: { wishlistId: string }) => item.wishlistId === 'remove-system-test').platform).toBe('Removal Platform');

    await page.locator('#new-system-name').fill('Removal Platform');
    await page.locator('.add-button').click();
    await expect(page.locator('.systems-row', { hasText: 'Removal Platform' })).toBeVisible();
    await page.locator('.admin-panel .popup-close').click();
    await page.getByRole('button', { name: 'Select Removal Platform' }).click();
    await expect(page.getByRole('button', { name: 'Open Preserved Owned Game' })).toBeVisible();
    await page.getByRole('button', { name: 'Show Game Wish List' }).click();
    await expect(page.getByRole('button', { name: 'Open Preserved Wanted Game' })).toBeVisible();
  } finally {
    await page.request.delete(`/api/media/${gameId}`, { headers });
    await page.request.delete('/api/wishlist/games/remove-system-test', { headers });
    await page.request.delete('/api/systems/removal-platform', { headers });
  }
});

test('renaming a system keeps its games visible and warns about browser-only wish-list entries', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const system = await page.request.post('/api/systems', { headers, data: {
    id: 'rename-browser-test', name: 'Original Platform', shortName: 'OLD',
  } });
  expect(system.ok()).toBeTruthy();
  const game = await page.request.post('/api/media', { headers, data: {
    title: 'Owned Rename Game', category: 'Games', platform: 'Original Platform',
    genre: 'Action', price_data_json: '{"price":10}',
  } });
  expect(game.ok()).toBeTruthy();
  const gameId = (await game.json()).id;
  const wishlist = await page.request.post('/api/wishlist/games/rename-browser-test', { headers, data: {
    title: 'Wanted Rename Game', category: 'Games', platform: 'Original Platform', genre: 'Action',
  } });
  expect(wishlist.ok()).toBeTruthy();
  await page.addInitScript(() => localStorage.setItem('ps2-game-wishlist', JSON.stringify([{
    id: -1, wishlistId: 'local-only', wishlistKind: 'games', title: 'Local Only',
    category: 'Games', platform: 'Original Platform', genre: 'Action',
  }])));

  try {
    const wishlistLoaded = page.waitForResponse('**/api/wishlist/games');
    await page.goto('/');
    await wishlistLoaded;
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.getByRole('button', { name: 'Select Original Platform' }).click();
    await expect(page.getByRole('button', { name: 'Open Owned Rename Game' })).toBeVisible();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-hub-card', { hasText: 'System Manager' }).click();
    await page.locator('.systems-row', { hasText: 'Original Platform' }).locator('.edit-button').click();
    await page.locator('#edit-system-name').fill('Renamed Platform');
    await page.locator('.save-button').click();
    await expect(page.locator('.systems-row', { hasText: 'Renamed Platform' })).toBeVisible();
    await expect(page.locator('.admin-error')).toContainText('Some local or pending game wish-list entries still use the old system name.');
    await page.locator('.admin-panel .popup-close').click();
    await expect(page.getByRole('button', { name: 'Open Owned Rename Game' })).toBeVisible();
    await page.getByRole('button', { name: 'Show Game Wish List' }).click();
    await expect(page.getByRole('button', { name: 'Open Wanted Rename Game' })).toBeVisible();
    const localOnly = await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-game-wishlist') || '[]')
      .find((item: { wishlistId: string }) => item.wishlistId === 'local-only'));
    expect(localOnly.platform).toBe('Original Platform');
  } finally {
    await page.request.delete(`/api/media/${gameId}`, { headers });
    await page.request.delete('/api/wishlist/games/rename-browser-test', { headers });
    await page.request.delete('/api/systems/rename-browser-test', { headers });
  }
});

test('system manager identifies platform mismatches without rewriting games', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  expect((await page.request.post('/api/systems', { headers, data: {
    id: 'mismatch-platform', name: 'Mismatch Platform', shortName: 'MIS',
  } })).ok()).toBeTruthy();
  const owned = await page.request.post('/api/media', { headers, data: {
    title: 'Mismatched Owned', category: 'Games', platform: 'mismatch platform',
    genre: 'Action', price_data_json: '{}',
  } });
  expect(owned.ok()).toBeTruthy();
  const id = (await owned.json()).id;
  expect((await page.request.post('/api/wishlist/games/mismatched-wanted', { headers, data: {
    title: 'Mismatched Wanted', category: 'Games', platform: 'mismatch platform', genre: 'Action',
  } })).ok()).toBeTruthy();
  try {
    const wishlistLoaded = page.waitForResponse('**/api/wishlist/games');
    await loginAsAdmin(page);
    await wishlistLoaded;
    await page.locator('.admin-hub-card', { hasText: 'System Manager' }).click();
    const warning = page.locator('.unmatched-platforms');
    await expect(warning).toContainText('Unmatched game platforms');
    await warning.locator('summary').click();
    await expect(warning).toContainText('"mismatch platform": 1 owned, 1 wish list');
    await expect(warning).toContainText('Edit their platforms');
    expect((await (await page.request.get(`/api/media/${id}`)).json()).platform).toBe('mismatch platform');
    const items = await (await page.request.get('/api/wishlist/games')).json();
    expect(items.find((item: { wishlistId: string }) => item.wishlistId === 'mismatched-wanted').platform).toBe('mismatch platform');
  } finally {
    await page.request.delete(`/api/media/${id}`, { headers });
    await page.request.delete('/api/wishlist/games/mismatched-wanted', { headers });
    await page.request.delete('/api/systems/mismatch-platform', { headers });
  }
});
