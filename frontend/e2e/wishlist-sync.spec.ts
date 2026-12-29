import { test, expect, type Page } from '@playwright/test';
import { mockSyncedWishlists } from './mock-synced-wishlists';

test.beforeEach(async ({ context }) => {
  await mockSyncedWishlists(context);
});

async function openGameWishlistManager(page: Page) {
  const loaded = page.waitForResponse('**/api/wishlist/games');
  await page.goto('/');
  await loaded;
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await page.locator('.admin-launch').click();
  if (await page.locator('#admin-password').isVisible()) {
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
  }
  await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
  await page.locator('.admin-subtabs').getByRole('button', { name: 'Games', exact: true }).click();
}

async function openMusicWishlistManager(page: Page) {
  await openGameWishlistManager(page);
  await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
}

async function editTitle(page: Page, title: string, nextTitle: string) {
  await page.locator('.admin-row', { hasText: title }).getByRole('button', { name: 'Edit' }).click();
  await page.locator('#admin-item-title').fill(nextTitle);
  await page.locator('.admin-form').getByRole('button', { name: 'Save Changes' }).click();
}

test('game wish-list creation stays ready for the next entry', async ({ page }) => {
  const suffix = Date.now();
  const firstTitle = `Quick Wish Game One ${suffix}`;
  const secondTitle = `Quick Wish Game Two ${suffix}`;
  await page.route('**/api/wishlist/games', route => route.fulfill({ json: [] }));
  await page.route('**/api/wishlist/games/changes/apply', route =>
    route.fulfill({ json: { status: 'applied', item: route.request().postDataJSON().item } }));
  await openGameWishlistManager(page);
  await page.getByRole('button', { name: 'Create New Game' }).click();
  const title = page.locator('#admin-item-title');
  await expect(title).toBeFocused();

  await title.fill(firstTitle);
  await page.locator('#admin-game-genres').selectOption('Action');
  await page.getByRole('button', { name: 'Save & Add Another' }).click();
  await expect(title).toHaveValue('');
  await expect(title).toBeFocused();
  await expect(page.locator('.admin-status')).toContainText('Ready for another');

  await title.fill(secondTitle);
  await page.locator('#admin-game-genres').selectOption('Action');
  await page.getByRole('button', { name: 'Create Wish List Item' }).click();
  await expect(page.locator('.admin-row', { hasText: firstTitle })).toBeVisible();
  await expect(page.locator('.admin-row', { hasText: secondTitle })).toBeVisible();
});

test('music wish-list creation stays ready for the next entry', async ({ page }) => {
  const suffix = Date.now();
  const firstTitle = `Quick Wish Album One ${suffix}`;
  const secondTitle = `Quick Wish Album Two ${suffix}`;
  await page.route('**/api/deezer/search', route => route.fulfill({ json: { results: [] } }));
  await openMusicWishlistManager(page);
  await page.getByRole('button', { name: 'Create New Album' }).click();
  const title = page.locator('#admin-item-title');
  await expect(title).toBeFocused();

  await title.fill(firstTitle);
  await page.locator('#admin-artist').fill('Test Artist');
  await page.locator('#admin-music-genre').selectOption('Rock');
  await page.getByRole('button', { name: 'Save & Add Another' }).click();
  await expect(title).toHaveValue('');
  await expect(title).toBeFocused();

  await title.fill(secondTitle);
  await page.locator('#admin-artist').fill('Test Artist');
  await page.locator('#admin-music-genre').selectOption('Rock');
  await page.getByRole('button', { name: 'Create Wish List Item' }).click();
  await expect(page.locator('.admin-row', { hasText: firstTitle })).toBeVisible();
  await expect(page.locator('.admin-row', { hasText: secondTitle })).toBeVisible();
});

test('console wish-list adds are available directly from the console wishlist view', async ({ page }) => {
  const suffix = Date.now();
  const firstName = `Quick Add Console One ${suffix}`;
  const secondName = `Quick Add Console Two ${suffix}`;
  const wishlistLoaded = page.waitForResponse('**/api/wishlist/games');
  await page.goto('/');
  await wishlistLoaded;
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await page.getByRole('button', { name: 'Show Console Wish List' }).click();
  await page.locator('.admin-launch').click();
  await page.locator('#admin-password').fill('test-admin-password');
  await page.getByRole('button', { name: 'Log In' }).click();
  await page.locator('.admin-panel .popup-close').click();

  await page.getByRole('button', { name: 'Add Console to Wish List' }).click();
  const name = page.locator('#wishlist-console-name');
  await expect(name).toBeFocused();
  await name.fill(firstName);
  await page.getByRole('button', { name: 'Save & Add Another' }).click();
  await expect(name).toHaveValue('');
  await expect(name).toBeFocused();
  await expect(page.locator('.admin-status')).toContainText('Ready for another');
  await name.fill(secondName);
  await page.getByRole('button', { name: 'Save Wish List Item' }).click();
  await expect(page.locator('.admin-row', { hasText: firstName })).toBeVisible();
  await expect(page.locator('.admin-row', { hasText: secondName })).toBeVisible();
});

test('album fetch tools preserve pressing identity and show partial-provider notes', async ({ page }) => {
  const notes = 'Release: https://musicbrainz.org/release/f31f2430-2d53-45f5-9c2c-bd83ea57e48a';
  const item = {
    id: -1, wishlistId: 'pressing-fetch', wishlistKind: 'music',
    title: 'Special Vinyl', category: 'Music', artist: 'Artist', genre: '',
    notes, cover_image: 'https://example.com/existing.jpg',
  };
  await page.addInitScript(item => localStorage.setItem('ps2-music-wishlist', JSON.stringify([item])), item);
  await page.route('**/api/media', route => route.fulfill({ json: [
    { id: 987, title: 'Owned Vinyl', category: 'Music', artist: 'Artist', genre: '' },
  ] }));
  await page.route('**/api/fetch-tools/music/987', route => route.fulfill({ json: {
    changed: false, status_note: 'Owned pressing has no cover.',
  } }));
  await page.route('**/api/fetch-tools/music-preview', route => {
    expect(route.request().postDataJSON()).toMatchObject({
      title: 'Special Vinyl', notes, mode: 'art', force: true, cover_image: item.cover_image,
    });
    return route.fulfill({ json: {
      changed: false, notes, coverImage: item.cover_image, status_note: 'Selected pressing has no cover.',
    } });
  });
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await page.locator('.admin-launch').click();
  await page.locator('#admin-password').fill('test-admin-password');
  await page.getByRole('button', { name: 'Log In' }).click();
  await page.locator('.admin-hub-card', { hasText: 'Fetch Tools' }).click();
  const row = page.locator('.fetch-tool-row', { hasText: 'Album Art' });
  await row.getByRole('button', { name: 'Re-fetch All' }).click();
  await expect(row.locator('.fetch-tool-status')).toContainText('Done. Updated 0/2.');
  await expect(row.locator('.fetch-tool-result-item')).toHaveCount(2);
  await expect(row.locator('.fetch-tool-result-item').first()).toContainText('Owned pressing has no cover.');
  await expect(row.locator('.fetch-tool-result-item').last()).toContainText('Selected pressing has no cover.');
  const document = await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || 'null'));
  expect(document.items[0]).toMatchObject({ notes, cover_image: item.cover_image });
});

for (const kind of ['games', 'music'] as const) {
  test(`fetch tools process ${kind} wish-list items after owned items`, async ({ page }) => {
    const item = {
      id: -1, wishlistId: `fetch-${kind}`, wishlistKind: kind, title: 'Wishlist Fetch Target',
      category: kind === 'games' ? 'Games' : 'Music', platform: 'PlayStation 2',
      artist: 'Artist', genre: 'Action',
    };
    const key = `ps2-${kind === 'games' ? 'game' : 'music'}-wishlist`;
    const owned = kind === 'music'
      ? [{ id: 987, title: 'Owned Fetch Target', category: 'Music', genre: 'Rock' }]
      : [];
    await page.addInitScript(({ key, item }) => localStorage.setItem(key, JSON.stringify([item])), { key, item });
    await page.route('**/api/media', route => route.fulfill({ json: owned }));
    await page.route('**/api/wishlist/games', route => route.fulfill({ json: [] }));
    await page.route('**/api/wishlist/games/changes/apply', route =>
      route.fulfill({ json: { status: 'applied', item: route.request().postDataJSON().item } }));
    await page.route('**/api/pricing/fetch/987', route => route.fulfill({ json: owned[0] }));
    const price = '{"value":25}';
    await page.route(`**/api/pricing/${kind === 'games' ? 'game' : 'music'}-data`, route =>
      route.fulfill({ json: { price_data_json: price } }));

    const overviewLoaded = page.waitForResponse('**/api/collection/overview');
    const wishlistLoaded = page.waitForResponse('**/api/wishlist/games');
    await page.goto('/');
    await Promise.all([overviewLoaded, wishlistLoaded]);
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-hub-card', { hasText: 'Fetch Tools' }).click();
    const row = page.locator('.fetch-tool-row', { hasText: kind === 'games' ? 'Game Price' : 'Album Price' });
    await row.getByRole('button', { name: 'Fetch Empty Only' }).click();
    await expect(row.locator('.fetch-tool-status')).toContainText(kind === 'games' ? 'Done. Updated 1/1.' : 'Done. Updated 2/2.');
    await expect.poll(() => page.evaluate(({ key, kind }) => {
      const stored = JSON.parse(localStorage.getItem(kind === 'music' ? `${key}-coordinated-v1` : key) || 'null');
      return (kind === 'music' ? stored?.items : stored)?.[0]?.price_data_json;
    }, { key, kind })).toBe(price);
  });

  test(`fetch tools do not overwrite ${kind} wish-list changes made during a request`, async ({ page }) => {
    const item = {
      id: -1, wishlistId: `fetch-changing-${kind}`, wishlistKind: kind,
      title: 'Wishlist Fetch Target', category: kind === 'games' ? 'Games' : 'Music',
      platform: 'PlayStation 2', artist: 'Artist', genre: 'Action',
    };
    const key = `ps2-${kind === 'games' ? 'game' : 'music'}-wishlist`;
    await page.addInitScript(({ key, item }) => localStorage.setItem(key, JSON.stringify([item])), { key, item });
    await page.route('**/api/media', route => route.fulfill({ json: [] }));
    await page.route('**/api/wishlist/games', route => route.fulfill({ json: [] }));
    let release = () => {};
    let requested = false;
    const gate = new Promise<void>(resolve => { release = resolve; });
    await page.route(`**/api/pricing/${kind === 'games' ? 'game' : 'music'}-data`, async route => {
      requested = true;
      await gate;
      await route.fulfill({ json: { price_data_json: '{"value":25}' } });
    });

    try {
      const overviewLoaded = page.waitForResponse('**/api/collection/overview');
      const wishlistLoaded = page.waitForResponse('**/api/wishlist/games');
      await page.goto('/');
      await Promise.all([overviewLoaded, wishlistLoaded]);
      await page.locator('.boot-screen').press('Space');
      await page.getByRole('button', { name: 'Games', exact: true }).click();
      await page.locator('.admin-launch').click();
      await page.locator('#admin-password').fill('test-admin-password');
      await page.getByRole('button', { name: 'Log In' }).click();
      await page.locator('.admin-hub-card', { hasText: 'Fetch Tools' }).click();
      const row = page.locator('.fetch-tool-row', { hasText: kind === 'games' ? 'Game Price' : 'Album Price' });
      await row.getByRole('button', { name: 'Fetch Empty Only' }).click();
      await expect.poll(() => requested).toBe(true);
      await page.evaluate(({ key, item }) => localStorage.setItem(key, JSON.stringify([{ ...item, title: 'Edited Elsewhere' }])), { key, item });
      release();
      await expect(row.locator('.fetch-tool-result-item')).toContainText('Wish list changed while fetching');
      const stored = await page.evaluate(key => JSON.parse(localStorage.getItem(key) || '[]'), key);
      expect(stored).toMatchObject([{ title: 'Edited Elsewhere' }]);
      expect(stored[0].price_data_json).toBeUndefined();
      if (kind === 'music') {
        const document = await page.evaluate(key => JSON.parse(localStorage.getItem(`${key}-coordinated-v1`) || 'null'), key);
        expect(document.items).toMatchObject([{ title: 'Edited Elsewhere' }]);
        expect(document.conflicts).toMatchObject([{ proposed: { price_data_json: '{"value":25}' } }]);
      }
    } finally {
      release();
    }
  });
}

test('fetch tools report a stopped wish-list job when the session expires', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('ps2-music-wishlist', JSON.stringify([{
    id: -1, wishlistId: 'fetch-expired', wishlistKind: 'music',
    title: 'Wishlist Fetch Target', category: 'Music', artist: 'Artist', genre: 'Rock',
  }])));
  await page.route('**/api/media', route => route.fulfill({ json: [] }));
  await page.route('**/api/pricing/music-data', route => route.fulfill({ status: 401 }));

  const overviewLoaded = page.waitForResponse('**/api/collection/overview');
  await page.goto('/');
  await overviewLoaded;
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await page.locator('.admin-launch').click();
  await page.locator('#admin-password').fill('test-admin-password');
  await page.getByRole('button', { name: 'Log In' }).click();
  await page.locator('.admin-hub-card', { hasText: 'Fetch Tools' }).click();
  const row = page.locator('.fetch-tool-row', { hasText: 'Album Price' });
  await row.getByRole('button', { name: 'Fetch Empty Only' }).click();
  await expect(row.locator('.fetch-tool-status')).toHaveText('Stopped at 0/1.');
  await expect(row.locator('.fetch-tool-error')).toHaveText('Session expired. Log in again.');
});

test('fetch tools report invalid wish-list responses instead of claiming no updates', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('ps2-music-wishlist', JSON.stringify([{
    id: -1, wishlistId: 'fetch-invalid', wishlistKind: 'music',
    title: 'Wishlist Fetch Target', category: 'Music', artist: 'Artist', genre: 'Rock',
  }])));
  await page.route('**/api/media', route => route.fulfill({ json: [] }));
  await page.route('**/api/pricing/music-data', route => route.fulfill({ status: 200, body: 'not JSON' }));

  const overviewLoaded = page.waitForResponse('**/api/collection/overview');
  await page.goto('/');
  await overviewLoaded;
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await page.locator('.admin-launch').click();
  await page.locator('#admin-password').fill('test-admin-password');
  await page.getByRole('button', { name: 'Log In' }).click();
  await page.locator('.admin-hub-card', { hasText: 'Fetch Tools' }).click();
  const row = page.locator('.fetch-tool-row', { hasText: 'Album Price' });
  await row.getByRole('button', { name: 'Fetch Empty Only' }).click();
  await expect(row.locator('.fetch-tool-result-item')).toContainText('Could not fetch album prices');
  await expect(row.locator('.fetch-tool-error')).toContainText('1 item failed');
});

for (const target of ['owned', 'owned provider', 'game wishlist', 'music wishlist'] as const) {
  test(`fetch tools retain HTTP errors for ${target}`, async ({ page }) => {
    const game = target === 'game wishlist';
    const owned = target.startsWith('owned');
    const item = {
      id: owned ? 987 : -1, wishlistId: 'http-error', wishlistKind: game ? 'games' : 'music',
      title: 'Fetch Target', category: game ? 'Games' : 'Music', platform: 'PlayStation 2',
      artist: 'Artist', genre: '',
    };
    if (!owned) {
      const key = game ? 'ps2-game-wishlist' : 'ps2-music-wishlist';
      await page.addInitScript(({ key, item }) => localStorage.setItem(key, JSON.stringify([item])), { key, item });
    }
    await page.route('**/api/media', route => route.fulfill({ json: owned ? [item] : [] }));
    await page.route('**/api/wishlist/games', route => route.fulfill({ json: [] }));
    const endpoint = owned ? '**/api/fetch-tools/music/987'
      : game ? '**/api/launchbox/game-data' : '**/api/fetch-tools/music-preview';
    const message = target === 'owned provider' ? 'Provider refused the request.' : 'HTTP 502';
    await page.route(endpoint, route => target === 'owned provider'
      ? route.fulfill({ status: 503, json: { detail: message } })
      : route.fulfill({ status: 502, contentType: 'text/html', body: 'Bad gateway' }));

    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-hub-card', { hasText: 'Fetch Tools' }).click();
    const row = page.locator('.fetch-tool-row', { hasText: game ? 'Game Art' : 'Album Art' });
    await row.getByRole('button', { name: 'Fetch Empty Only' }).click();
    await expect(row.locator('.fetch-tool-status')).toHaveText('Done. Updated 0/1.');
    await expect(row.locator('.fetch-tool-result-item')).toContainText(message);
    await expect(row.locator('.fetch-tool-error')).toContainText(`Latest error: ${target === 'owned provider' ? message : 'Request failed (HTTP 502'}`);
  });
}

for (const action of ['cancel', 'close'] as const) {
  test(`${action} prevents an in-flight wish-list fetch from applying its result`, async ({ page }) => {
    const item = {
      id: -1, wishlistId: 'fetch-cancel', wishlistKind: 'music',
      title: 'Wishlist Fetch Target', category: 'Music', artist: 'Artist', genre: 'Rock',
    };
    await page.addInitScript(item => localStorage.setItem('ps2-music-wishlist', JSON.stringify([item])), item);
    await page.route('**/api/media', route => route.fulfill({ json: [] }));
    let release = () => {};
    let requested = false;
    const gate = new Promise<void>(resolve => { release = resolve; });
    await page.route('**/api/pricing/music-data', async route => {
      requested = true;
      await gate;
      await route.fulfill({ json: { price_data_json: '{"value":25}' } });
    });

    try {
      const overviewLoaded = page.waitForResponse('**/api/collection/overview');
      await page.goto('/');
      await overviewLoaded;
      await page.locator('.boot-screen').press('Space');
      await page.getByRole('button', { name: 'Games', exact: true }).click();
      await page.locator('.admin-launch').click();
      await page.locator('#admin-password').fill('test-admin-password');
      await page.getByRole('button', { name: 'Log In' }).click();
      await page.locator('.admin-hub-card', { hasText: 'Fetch Tools' }).click();
      const panel = page.locator('.fetch-tools-panel');
      const row = panel.locator('.fetch-tool-row', { hasText: 'Album Price' });
      await row.getByRole('button', { name: 'Fetch Empty Only' }).click();
      await expect.poll(() => requested).toBe(true);
      if (action === 'cancel') {
        await panel.getByRole('button', { name: 'Cancel', exact: true }).click();
      } else {
        await panel.getByRole('button', { name: 'Close fetch tools' }).click();
        await page.locator('.admin-hub-card', { hasText: 'Fetch Tools' }).click();
      }
      const refresh = page.waitForResponse('**/api/media');
      release();
      await refresh;
      await expect(row.locator('.fetch-tool-status')).toHaveText(action === 'cancel' ? 'Stopped at 0/1.' : 'Idle.');
      expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || 'null').items)).toEqual([item]);
    } finally {
      release();
    }
  });
}

test('separate devices merge different items and resolve same-item conflicts', async ({ page, browser }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  for (const [id, title] of [['sync-first', 'First Original'], ['sync-second', 'Second Original']]) {
    const response = await page.request.post(`/api/wishlist/games/${id}`, {
      headers, data: { title, category: 'Games', platform: 'PlayStation 2', genre: 'Action' },
    });
    expect(response.ok()).toBeTruthy();
  }
  const context = await browser.newContext({ baseURL: 'http://127.0.0.1:14765' });
  const other = await context.newPage();
  try {
    await openGameWishlistManager(page);
    await openGameWishlistManager(other);
    await expect(page.locator('.admin-row', { hasText: 'First Original' })).toBeVisible();
    await expect(other.locator('.admin-row', { hasText: 'Second Original' })).toBeVisible();

    await editTitle(page, 'First Original', 'First from Device One');
    await expect.poll(async () => {
      const items = await (await page.request.get('/api/wishlist/games')).json();
      return items.find((item: { wishlistId: string }) => item.wishlistId === 'sync-first')?.title;
    }).toBe('First from Device One');
    await editTitle(other, 'Second Original', 'Second from Device Two');
    await expect.poll(async () => {
      const items = await (await page.request.get('/api/wishlist/games')).json();
      return items.find((item: { wishlistId: string }) => item.wishlistId === 'sync-second')?.title;
    }).toBe('Second from Device Two');

    await editTitle(other, 'First Original', 'First from Device Two');
    const alert = other.locator('.wishlist-sync-alert');
    await expect(alert).toContainText('Game wish list conflict');
    await alert.getByText('Compare local and server versions').click();
    await expect(alert).toContainText('First from Device One');
    await expect(alert).toContainText('First from Device Two');
    await editTitle(other, 'Second from Device Two', 'Second Final');
    await expect.poll(async () => {
      const items = await (await page.request.get('/api/wishlist/games')).json();
      return items.find((item: { wishlistId: string }) => item.wishlistId === 'sync-second')?.title;
    }).toBe('Second Final');
    await alert.getByRole('button', { name: 'Keep local change' }).click();
    await expect(alert).toHaveCount(0);
    await expect.poll(async () => {
      const items = await (await page.request.get('/api/wishlist/games')).json();
      return items.find((item: { wishlistId: string }) => item.wishlistId === 'sync-first')?.title;
    }).toBe('First from Device Two');
    const finalItems = await (await page.request.get('/api/wishlist/games')).json();
    expect(finalItems.find((item: { wishlistId: string }) => item.wishlistId === 'sync-second').title).toBe('Second Final');

    await editTitle(page, 'First from Device One', 'Another Local Edit');
    const firstAlert = page.locator('.wishlist-sync-alert');
    await expect(firstAlert).toContainText('Game wish list conflict');
    await firstAlert.getByRole('button', { name: 'Use server version' }).click();
    await expect(firstAlert).toHaveCount(0);
    await expect(page.locator('.admin-row', { hasText: 'First from Device Two' })).toBeVisible();
  } finally {
    await context.close();
    await page.request.delete('/api/wishlist/games/sync-first', { headers });
    await page.request.delete('/api/wishlist/games/sync-second', { headers });
  }
});

for (const detail of [{}, { current: { wishlistId: 'wrong-entry', title: 'Wrong Game' } }]) {
  test(`invalid conflict data preserves the pending game edit: ${JSON.stringify(detail)}`, async ({ page }) => {
    const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
    const headers = { Authorization: `Bearer ${(await login.json()).token}` };
    const id = 'invalid-conflict';
    await page.request.post(`/api/wishlist/games/${id}`, {
      headers, data: { title: 'Conflict Original', category: 'Games', platform: 'PlayStation 2', genre: 'Action' },
    });
    try {
      await openGameWishlistManager(page);
      await page.route('**/api/wishlist/games/changes/apply', route =>
        route.fulfill({ status: 409, json: { detail } }));
      await editTitle(page, 'Conflict Original', 'Preserved Edit');
      const alert = page.locator('.wishlist-sync-alert');
      await expect(alert).toContainText('could not be synced');
      await expect(alert).not.toContainText('Game wish list conflict');
      const pending = await page.evaluate(() => Object.keys(localStorage)
        .filter(key => key.startsWith('ps2-game-wishlist-change-'))
        .map(key => JSON.parse(localStorage.getItem(key) || 'null')));
      expect(pending).toContainEqual(expect.objectContaining({ wishlistId: id, item: expect.objectContaining({ title: 'Preserved Edit' }) }));
      await page.unroute('**/api/wishlist/games/changes/apply');
      await alert.getByRole('button', { name: 'Retry wish list sync' }).click();
      await expect.poll(async () => (await (await page.request.get('/api/wishlist/games')).json())
        .find((item: { wishlistId: string }) => item.wishlistId === id)?.title).toBe('Preserved Edit');
    } finally {
      await page.request.delete(`/api/wishlist/games/${id}`, { headers });
    }
  });
}

test('unsynced changes survive a reload and retry without replacing other items', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  for (const id of ['offline-first', 'offline-second']) {
    const response = await page.request.post(`/api/wishlist/games/${id}`, {
      headers, data: { title: id, category: 'Games', platform: 'PlayStation 2', genre: 'Action' },
    });
    expect(response.ok()).toBeTruthy();
  }
  try {
    await openGameWishlistManager(page);
    await page.route('**/api/wishlist/games/changes/apply', route => route.abort());
    await editTitle(page, 'offline-first', 'Offline Changed');
    await expect(page.locator('.wishlist-sync-alert')).toContainText('could not be synced');
    expect(await page.evaluate(() => Object.keys(localStorage).some(key => key.startsWith('ps2-game-wishlist-change-')))).toBe(true);
    await page.locator('.admin-panel .popup-close').click();
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.locator('.wishlist-sync-banner')).toBeInViewport();

    await page.unroute('**/api/wishlist/games/changes/apply');
    await page.reload();
    await expect.poll(async () => {
      const items = await (await page.request.get('/api/wishlist/games')).json();
      return items.find((item: { wishlistId: string }) => item.wishlistId === 'offline-first')?.title;
    }).toBe('Offline Changed');
    const items = await (await page.request.get('/api/wishlist/games')).json();
    expect(items.some((item: { wishlistId: string }) => item.wishlistId === 'offline-second')).toBe(true);
    await expect.poll(() => page.evaluate(() => Object.keys(localStorage).some(
      key => key.startsWith('ps2-game-wishlist-change-')
    ))).toBe(false);
  } finally {
    await page.request.delete('/api/wishlist/games/offline-first', { headers });
    await page.request.delete('/api/wishlist/games/offline-second', { headers });
  }
});

test('tabs sharing browser storage do not overwrite a conflicting game', async ({ page, context }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  await page.request.post('/api/wishlist/games/shared-tab', {
    headers, data: { title: 'Shared Original', category: 'Games', platform: 'PlayStation 2', genre: 'Action' },
  });
  const other = await context.newPage();
  try {
    await openGameWishlistManager(page);
    await openGameWishlistManager(other);
    await editTitle(page, 'Shared Original', 'First Tab Change');
    await expect.poll(async () => {
      const items = await (await page.request.get('/api/wishlist/games')).json();
      return items.find((item: { wishlistId: string }) => item.wishlistId === 'shared-tab')?.title;
    }).toBe('First Tab Change');
    await editTitle(other, 'Shared Original', 'Second Tab Change');
    const alert = other.locator('.wishlist-sync-alert');
    await expect(alert).toContainText('Game wish list conflict');
    await alert.getByRole('button', { name: 'Use server version' }).click();
    await expect(other.locator('.admin-row', { hasText: 'First Tab Change' })).toBeVisible();
    const items = await (await page.request.get('/api/wishlist/games')).json();
    expect(items.find((item: { wishlistId: string }) => item.wishlistId === 'shared-tab').title).toBe('First Tab Change');
  } finally {
    await other.close();
    await page.request.delete('/api/wishlist/games/shared-tab', { headers });
  }
});

test('expired sync sessions preserve pending changes until login', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  await page.request.post('/api/wishlist/games/expired-sync', {
    headers, data: { title: 'Expired Original', category: 'Games', platform: 'PlayStation 2', genre: 'Action' },
  });
  try {
    await openGameWishlistManager(page);
    await page.route('**/api/wishlist/games/changes/apply', route => route.fulfill({ status: 401 }));
    await editTitle(page, 'Expired Original', 'Expired Updated');
    await expect(page.locator('.wishlist-sync-alert')).toContainText('session expired');
    await expect(page.locator('#admin-password')).toBeVisible();
    expect(await page.evaluate(() => Object.keys(localStorage).some(key => key.startsWith('ps2-game-wishlist-change-')))).toBe(true);

    await page.unroute('**/api/wishlist/games/changes/apply');
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await expect.poll(async () => {
      const items = await (await page.request.get('/api/wishlist/games')).json();
      return items.find((item: { wishlistId: string }) => item.wishlistId === 'expired-sync')?.title;
    }).toBe('Expired Updated');
  } finally {
    await page.request.delete('/api/wishlist/games/expired-sync', { headers });
  }
});

test('browser storage failures keep edits in memory and allow retry', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  await page.request.post('/api/wishlist/games/storage-error', {
    headers, data: { title: 'Storage Original', category: 'Games', platform: 'PlayStation 2', genre: 'Action' },
  });
  await page.addInitScript(() => {
    const setItem = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key, value) {
      if (key.startsWith('ps2-game-wishlist-change-') && sessionStorage.getItem('fail-wishlist-storage') === 'yes') {
        throw new DOMException('Storage full', 'QuotaExceededError');
      }
      return setItem.call(this, key, value);
    };
  });
  try {
    await openGameWishlistManager(page);
    await page.evaluate(() => sessionStorage.setItem('fail-wishlist-storage', 'yes'));
    await editTitle(page, 'Storage Original', 'Storage Updated');
    const alert = page.locator('.wishlist-sync-alert');
    await expect(alert).toContainText('could not be saved in browser storage');
    await page.evaluate(() => sessionStorage.removeItem('fail-wishlist-storage'));
    await alert.getByRole('button', { name: 'Retry saving locally' }).click();
    await expect(alert).toHaveCount(0);
    await expect.poll(async () => {
      const items = await (await page.request.get('/api/wishlist/games')).json();
      return items.find((item: { wishlistId: string }) => item.wishlistId === 'storage-error')?.title;
    }).toBe('Storage Updated');
  } finally {
    await page.request.delete('/api/wishlist/games/storage-error', { headers });
  }
});

for (const kind of ['console', 'games', 'music'] as const) {
  test(`unreadable ${kind} wish-list storage is preserved and blocks writes`, async ({ page }) => {
    const key = `ps2-${kind === 'games' ? 'game' : kind}-wishlist`;
    const stored = kind === 'console'
      ? '{"not":"an array"}'
      : kind === 'games'
        ? '{invalid json'
        : JSON.stringify([{ wishlistId: 'duplicate' }, { wishlistId: 'duplicate' }]);
    await page.addInitScript(({ key, stored, kind }) => {
      localStorage.setItem(key, stored);
      if (kind !== 'games') localStorage.setItem('ps2-game-wishlist', JSON.stringify([{
        wishlistId: 'other-list', wishlistKind: 'games', id: -1, title: 'Other List', category: 'Games',
      }]));
    }, { key, stored, kind });
    let transferAttempts = 0;
    await page.route('**/api/wishlist/transfers/**', route => {
      transferAttempts += 1;
      return route.fulfill({ json: { id: 101 } });
    });
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    const alert = page.locator('.wishlist-sync-alert');
    await expect(alert).toContainText(`The stored ${kind} wish list cannot be read safely`);
    await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
    await page.locator('.admin-subtabs').getByRole('button', {
      name: kind === 'console' ? 'Consoles' : kind === 'games' ? 'Games' : 'Music', exact: true,
    }).click();
    await page.getByRole('button', {
      name: kind === 'console' ? 'Create New Console' : kind === 'games' ? 'Create New Game' : 'Create New Album',
    }).click();
    const input = page.locator(kind === 'console' ? '#wishlist-console-name' : '#admin-item-title');
    await input.fill('Unsaved Draft');
    if (kind === 'games') {
      await page.locator('#admin-platform').selectOption({ label: 'PlayStation 2' });
      await page.locator('#admin-game-genres').selectOption('Action');
    } else if (kind === 'music') {
      await page.locator('#admin-music-genre').selectOption({ index: 1 });
    }
    await page.getByRole('button', {
      name: kind === 'console' ? 'Save Wish List Item' : 'Create Wish List Item',
    }).click();
    await expect(input).toHaveValue('Unsaved Draft');
    expect(await page.evaluate(key => localStorage.getItem(key), key)).toBe(stored);
    await page.locator('.bulk-add-button').click();
    await expect(page.locator('.bulk-add-status')).toContainText('Transfer blocked until the wish list storage issue is resolved.');
    expect(transferAttempts).toBe(0);
    if (kind === 'games') {
      expect(await page.evaluate(() => Object.keys(localStorage).filter(key => key.startsWith('ps2-game-wishlist-change-')))).toEqual([]);
    }

    await page.evaluate(key => localStorage.setItem(key, '[]'), key);
    await page.getByRole('button', {
      name: kind === 'console' ? 'Save Wish List Item' : kind === 'games' ? 'Save Changes' : 'Create Wish List Item',
    }).click();
    await expect(alert).toContainText('Copy any unsaved edits before reloading.');
    expect(await page.evaluate(key => localStorage.getItem(key), key)).toBe('[]');
    await expect(input).toHaveValue('Unsaved Draft');
  });
}

for (const kind of ['console', 'music'] as const) {
  test(`${kind} wish-list storage failures keep a new draft and allow retry without duplicates`, async ({ page }) => {
    const key = `ps2-${kind}-wishlist`;
    await page.addInitScript(key => {
      const setItem = Storage.prototype.setItem;
      Storage.prototype.setItem = function (storageKey, value) {
        if (storageKey === `${key}-coordinated-v1` && sessionStorage.getItem('fail-local-wishlist') === 'yes') {
          throw new DOMException('Storage full', 'QuotaExceededError');
        }
        return setItem.call(this, storageKey, value);
      };
    }, key);
    await openGameWishlistManager(page);
    await page.locator('.admin-subtabs').getByRole('button', { name: kind === 'console' ? 'Consoles' : 'Music', exact: true }).click();
    await page.getByRole('button', { name: kind === 'console' ? 'Create New Console' : 'Create New Album' }).click();
    const input = page.locator(kind === 'console' ? '#wishlist-console-name' : '#admin-item-title');
    await input.fill('Recovered Draft');
    if (kind === 'music') await page.locator('#admin-music-genre').selectOption({ index: 1 });
    await page.evaluate(() => sessionStorage.setItem('fail-local-wishlist', 'yes'));
    await page.getByRole('button', { name: kind === 'console' ? 'Save Wish List Item' : 'Create Wish List Item' }).click();
    const alert = page.locator('.wishlist-sync-alert');
    await expect(alert).toContainText(`The ${kind} wish list could not be coordinated or saved`);
    await expect(input).toHaveValue('Recovered Draft');
    await page.evaluate(() => sessionStorage.removeItem('fail-local-wishlist'));
    await alert.getByRole('button', { name: `Retry ${kind} wish list storage` }).click();
    await expect(alert).toHaveCount(0);
    await page.getByRole('button', { name: kind === 'console' ? 'Save Wish List Item' : 'Create Wish List Item' }).click();
    await expect.poll(() => page.evaluate(key => JSON.parse(localStorage.getItem(`${key}-coordinated-v1`) || 'null').items.length, key)).toBe(1);
    const items = await page.evaluate(key => JSON.parse(localStorage.getItem(`${key}-coordinated-v1`) || 'null').items, key);
    expect(items).toHaveLength(1);
    expect(kind === 'console' ? items[0].name : items[0].title).toBe('Recovered Draft');
  });
}

test('a delayed game wish-list response cannot overwrite storage that became unreadable', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('ps2-game-wishlist', '[]'));
  let release = () => {};
  let requested = false;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/wishlist/games', async route => {
    requested = true;
    await gate;
    await route.fulfill({ json: [] });
  });
  try {
    await page.goto('/');
    await expect.poll(() => requested).toBe(true);
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.evaluate(() => localStorage.setItem('ps2-game-wishlist', '{invalid after load'));
    release();
    await expect(page.locator('.wishlist-sync-banner')).toContainText('Wish list needs attention');
    expect(await page.evaluate(() => localStorage.getItem('ps2-game-wishlist'))).toBe('{invalid after load');
  } finally {
    release();
  }
});

test('an invalid game wish-list response does not replace valid local entries', async ({ page }) => {
  const local = [{
    id: -1, wishlistId: 'local-entry', wishlistKind: 'games',
    title: 'Local Entry', category: 'Games', platform: 'PlayStation 2', genre: 'Action',
  }];
  await page.addInitScript(items => localStorage.setItem('ps2-game-wishlist', JSON.stringify(items)), local);
  await page.route('**/api/wishlist/games', route => route.fulfill({ json: [{ wishlistId: 'local-entry' }] }));
  const loaded = page.waitForResponse('**/api/wishlist/games');
  await page.goto('/');
  await loaded;
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await expect(page.locator('.wishlist-sync-banner')).toContainText('Game wish list needs attention');
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-game-wishlist') || '[]'))).toEqual(local);
});

test('new wish-list games get distinct IDs while legacy new IDs remain editable', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  await page.request.post('/api/wishlist/games/new', {
    headers, data: { title: 'Legacy Game', category: 'Games', platform: 'PlayStation 2', genre: 'Action' },
  });
  try {
    await openGameWishlistManager(page);
    for (const title of ['First New Game', 'Second New Game']) {
      await page.getByRole('button', { name: 'Create New Game' }).click();
      await page.locator('#admin-item-title').fill(title);
      await page.locator('#admin-platform').selectOption({ label: 'PlayStation 2' });
      await page.locator('#admin-game-genres').selectOption('Action');
      await page.getByRole('button', { name: 'Create Wish List Item' }).click();
      await expect(page.locator('.admin-row', { hasText: title })).toBeVisible();
    }
    await expect.poll(async () => (await (await page.request.get('/api/wishlist/games')).json())
      .filter((item: { title: string }) => ['First New Game', 'Second New Game'].includes(item.title)).length).toBe(2);
    await editTitle(page, 'Legacy Game', 'Legacy Updated');
    await expect.poll(async () => {
      const items = await (await page.request.get('/api/wishlist/games')).json();
      return items.find((item: { wishlistId: string }) => item.wishlistId === 'new')?.title;
    }).toBe('Legacy Updated');
  } finally {
    const items = await (await page.request.get('/api/wishlist/games')).json();
    for (const item of items) {
      if (item.wishlistId === 'new' || ['First New Game', 'Second New Game'].includes(item.title)) {
        await page.request.delete(`/api/wishlist/games/${encodeURIComponent(item.wishlistId)}`, { headers });
      }
    }
  }
});

test('new console and music wish-list items also get distinct IDs', async ({ page }) => {
  await openGameWishlistManager(page);
  await page.locator('.admin-subtabs').getByRole('button', { name: 'Consoles', exact: true }).click();
  for (const name of ['First System', 'Second System']) {
    await page.getByRole('button', { name: 'Create New Console' }).click();
    await page.locator('#wishlist-console-name').fill(name);
    await page.getByRole('button', { name: 'Save Wish List Item' }).click();
    await expect(page.locator('.admin-row', { hasText: name })).toBeVisible();
  }
  await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
  for (const title of ['First Album', 'Second Album']) {
    await page.getByRole('button', { name: 'Create New Album' }).click();
    await page.locator('#admin-item-title').fill(title);
    await page.locator('#admin-music-genre').selectOption({ index: 1 });
    await page.getByRole('button', { name: 'Create Wish List Item' }).click();
    await expect(page.locator('.admin-row', { hasText: title })).toBeVisible();
  }
  for (const key of ['ps2-console-wishlist', 'ps2-music-wishlist']) {
    const ids = await page.evaluate(key => JSON.parse(localStorage.getItem(`${key}-coordinated-v1`) || 'null').items
      .map((item: { wishlistId: string }) => item.wishlistId), key);
    expect(ids).toHaveLength(2);
    expect(new Set(ids).size).toBe(2);
    expect(ids).not.toContain('new');
  }
});

test('a delayed initial wish-list response cannot overwrite a newer edit', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  await page.request.post('/api/wishlist/games/delayed-load', {
    headers, data: { title: 'Delayed Original', category: 'Games', platform: 'PlayStation 2', genre: 'Action' },
  });
  const initial = await (await page.request.get('/api/wishlist/games')).json();
  await page.addInitScript(items => localStorage.setItem('ps2-game-wishlist', JSON.stringify(items)), initial);
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  let requests = 0;
  await page.route('**/api/wishlist/games', async route => {
    const response = await route.fetch();
    requests += 1;
    if (requests === 1) {
      await gate;
    }
    await route.fulfill({ response });
  });
  try {
    await page.goto('/', { waitUntil: 'domcontentloaded' });
    await expect.poll(() => requests).toBe(1);
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
    await page.locator('.admin-subtabs').getByRole('button', { name: 'Games', exact: true }).click();
    await editTitle(page, 'Delayed Original', 'Delayed Updated');
    await expect.poll(async () => {
      const items = await (await page.request.get('/api/wishlist/games')).json();
      return items.find((item: { wishlistId: string }) => item.wishlistId === 'delayed-load')?.title;
    }).toBe('Delayed Updated');
    release();
    await expect.poll(() => requests).toBeGreaterThanOrEqual(2);
    await expect(page.locator('.admin-row', { hasText: 'Delayed Updated' })).toBeVisible();
    await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem('ps2-game-wishlist') || '[]')
      .find((item: { wishlistId: string }) => item.wishlistId === 'delayed-load')?.title)).toBe('Delayed Updated');
  } finally {
    release();
    await page.request.delete('/api/wishlist/games/delayed-load', { headers });
  }
});

test('editing a game preserves unedited metadata and still saves changed release dates', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const price = '{"average":{"cib":{"value":39.5}}}';
  const created = await page.request.post('/api/wishlist/games/metadata-game', {
    headers,
    data: {
      title: 'Metadata Game', category: 'Games', platform: 'PlayStation 2', genre: 'Action',
      genres: null, year_released: 2004, release_date: null, rating: null, cooperative: null,
      publisher: 'Publisher One; Publisher Two', artist: 'Original Artist', format: 'Disc', region: 'NTSC-U', tags: 'kept tag',
      price_data_json: price, price_last_fetched_at: '2025-01-02T03:04:05Z',
    },
  });
  expect(created.ok()).toBeTruthy();
  try {
    await openGameWishlistManager(page);
    await editTitle(page, 'Metadata Game', 'Renamed Metadata Game');
    await expect.poll(async () => {
      const items = await (await page.request.get('/api/wishlist/games')).json();
      return items.find((item: { wishlistId: string }) => item.wishlistId === 'metadata-game')?.title;
    }).toBe('Renamed Metadata Game');
    let items = await (await page.request.get('/api/wishlist/games')).json();
    expect(items.find((item: { wishlistId: string }) => item.wishlistId === 'metadata-game')).toMatchObject({
      genre: 'Action', genres: null, year_released: 2004, release_date: null, rating: null,
      cooperative: null, publisher: 'Publisher One; Publisher Two', artist: 'Original Artist',
      format: 'Disc', region: 'NTSC-U', tags: 'kept tag', price_data_json: price, price_last_fetched_at: '2025-01-02T03:04:05Z',
    });

    await page.locator('.admin-row', { hasText: 'Renamed Metadata Game' }).getByRole('button', { name: 'Edit' }).click();
    await page.locator('#admin-release-date').fill('2005-04-03');
    await page.locator('.admin-form').getByRole('button', { name: 'Save Changes' }).click();
    await expect.poll(async () => {
      const current = await (await page.request.get('/api/wishlist/games')).json();
      return current.find((item: { wishlistId: string }) => item.wishlistId === 'metadata-game')?.release_date;
    }).toBe('2005-04-03');
    items = await (await page.request.get('/api/wishlist/games')).json();
    expect(items.find((item: { wishlistId: string }) => item.wishlistId === 'metadata-game')).toMatchObject({
      year_released: 2005, format: 'Disc', region: 'NTSC-U', price_data_json: price, tags: 'kept tag',
    });
  } finally {
    await page.request.delete('/api/wishlist/games/metadata-game', { headers });
  }
});

test('editing a music wish-list entry retains local-only metadata and pricing', async ({ page }) => {
  const price = '{"average":{"standard":{"value":25}}}';
  const album = {
    id: -10, wishlistId: 'metadata-album', wishlistKind: 'music', title: 'Metadata Album',
    category: 'Music', platform: 'CD', genre: 'Rock', genres: 'Rock, Pop',
    year_released: 2001, release_date: null, rating: 'E', players: 2, cooperative: 'Yes',
    artist: 'Artist', publisher: 'Label', format: 'CD', region: 'US',
    cover_image: null, spine_image: null, disc_image: null, tags: 'favorite',
    notes: 'original notes', star_rating: null, price_data_json: price,
    price_last_fetched_at: '2025-02-03T04:05:06Z',
  };
  await page.addInitScript(item => localStorage.setItem('ps2-music-wishlist', JSON.stringify([item])), album);
  await openGameWishlistManager(page);
  await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
  await editTitle(page, 'Metadata Album', 'Renamed Album');
  await expect(page.locator('.admin-row', { hasText: 'Renamed Album' })).toBeVisible();
  const saved = await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || 'null').items[0]);
  expect(saved).toMatchObject({
    title: 'Renamed Album', platform: 'CD', genres: 'Rock, Pop', year_released: 2001,
    release_date: null, rating: 'E', players: 2, cooperative: 'Yes', publisher: 'Label',
    format: 'CD', region: 'US', tags: 'favorite', price_data_json: price,
    price_last_fetched_at: '2025-02-03T04:05:06Z',
  });

  await page.getByRole('button', { name: 'Create New Album' }).click();
  await page.locator('#admin-item-title').fill('New Album');
  await page.locator('#admin-music-genre').selectOption('Rock');
  await page.locator('.admin-form').getByRole('button', { name: 'Create Wish List Item' }).click();
  await expect(page.locator('.admin-row', { hasText: 'New Album' })).toBeVisible();
  const created = await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || 'null').items
    .find((item: { title: string }) => item.title === 'New Album'));
  expect(created).toMatchObject({
    platform: null, genre: 'Rock', genres: 'Rock', publisher: null, format: null, region: null, tags: null,
    price_data_json: null, price_last_fetched_at: null,
  });
});

test('invalid price responses preserve wish-list pricing for refresh and selected alternatives', async ({ page }) => {
  const originalPrice = '{"average":{"standard":{"value":25}}}';
  const refreshedPrice = '{"average":{"standard":{"value":30}}}';
  const selectedPrice = '{"average":{"standard":{"value":40}}}';
  const album = {
    id: -10, wishlistId: 'price-review-album', wishlistKind: 'music', title: 'Price Review Album',
    category: 'Music', platform: 'CD', genre: 'Rock', artist: 'Test Artist',
    price_data_json: originalPrice, price_last_fetched_at: '2025-02-03T04:05:06Z',
  };
  await page.addInitScript(item => localStorage.setItem('ps2-music-wishlist', JSON.stringify([item])), album);
  let attempts = 0;
  await page.route('**/api/pricing/fetch-wishlist', async route => {
    attempts += 1;
    if (attempts === 1 || attempts === 3) {
      await route.fulfill({ json: {} });
    } else {
      await route.fulfill({ json: {
        price_data_json: attempts === 2 ? refreshedPrice : selectedPrice,
        price_last_fetched_at: '2026-03-04T05:06:07Z',
      } });
    }
  });
  await page.route('**/api/pricing/music-candidates', route => route.fulfill({
    json: { results: [{ title: 'Selected Pressing', release_id: 42, lowest_price: 40 }] },
  }));
  const storedPrice = () => page.evaluate(() => {
    const coordinated = JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || 'null');
    return (coordinated?.items ?? JSON.parse(localStorage.getItem('ps2-music-wishlist') || '[]'))[0].price_data_json;
  });

  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Music', exact: true }).click();
  await page.locator('.admin-launch').click();
  await page.locator('#admin-password').fill('test-admin-password');
  await page.getByRole('button', { name: 'Log In' }).click();
  await expect(page.locator('.admin-hub-card').first()).toBeVisible();
  await page.locator('.admin-panel .popup-close').click();
  await page.getByRole('button', { name: 'Show Music Wish List' }).click();
  await page.getByRole('button', { name: 'Open Price Review Album' }).click();
  await page.getByRole('button', { name: 'Expand price details' }).click();
  await page.getByRole('button', { name: 'Fetch Price Data' }).click();
  await expect(page.locator('.details-price-fetch-state')).toContainText('Could not fetch price data');
  expect(await storedPrice()).toBe(originalPrice);
  await page.getByRole('button', { name: 'Fetch Price Data' }).click();
  await expect.poll(storedPrice).toBe(refreshedPrice);

  await page.getByRole('button', { name: 'Show Alternatives' }).click();
  const option = page.locator('.details-price-alternative-option', { hasText: 'Selected Pressing' });
  await option.click();
  await expect(page.locator('.details-price-fetch-state')).toContainText('Could not apply the selected pricing source');
  expect(await storedPrice()).toBe(refreshedPrice);
  const selectedRequest = page.waitForRequest(request =>
    request.url().endsWith('/api/pricing/fetch-wishlist') && request.postDataJSON().release_id === 42);
  await option.click();
  await selectedRequest;
  await expect.poll(storedPrice).toBe(selectedPrice);
});

for (const kind of ['console', 'music'] as const) {
  test(`${kind} tabs merge different entries and preserve same-entry conflicts across reloads`, async ({ page, context }) => {
    const key = `ps2-${kind}-wishlist`;
    const items = ['First Original', 'Second Original'].map((name, index) => kind === 'console'
      ? { wishlistId: `item-${index}`, wishlistKind: kind, id: `console-${index}`, name, shortName: 'SYS', logo: 'SYS' }
      : { wishlistId: `item-${index}`, wishlistKind: kind, id: -index - 1, title: name, category: 'Music', artist: 'Artist', genre: 'Rock' });
    await page.addInitScript(({ key, items }) => localStorage.setItem(key, JSON.stringify(items)), { key, items });
    const other = await context.newPage();
    const input = kind === 'console' ? '#wishlist-console-name' : '#admin-item-title';
    const save = kind === 'console' ? 'Save Wish List Item' : 'Save Changes';
    const section = kind === 'console' ? 'Consoles' : 'Music';
    async function openManager(target: Page) {
      await openGameWishlistManager(target);
      await target.locator('.admin-subtabs').getByRole('button', { name: section, exact: true }).click();
    }
    async function beginEdit(target: Page, original: string, value: string) {
      await target.locator('.admin-row', { hasText: original }).getByRole('button', { name: 'Edit' }).click();
      await target.locator(input).fill(value);
    }
    async function saveEdit(target: Page) {
      await target.locator('.admin-form').getByRole('button', { name: save }).click();
    }

    try {
      await openManager(page);
      await openManager(other);
      await beginEdit(page, 'First Original', 'First Changed');
      await beginEdit(other, 'Second Original', 'Second Changed');
      await saveEdit(page);
      await expect(page.locator('.admin-row', { hasText: 'First Changed' })).toBeVisible();
      await saveEdit(other);
      await expect(other.locator('.admin-row', { hasText: 'Second Changed' })).toBeVisible();
      await expect(other.locator('.admin-row', { hasText: 'First Changed' })).toBeVisible();

      await beginEdit(page, 'First Changed', 'First Current');
      await beginEdit(other, 'First Changed', 'First Proposed');
      await saveEdit(page);
      await expect(page.locator('.admin-row', { hasText: 'First Current' })).toBeVisible();
      await saveEdit(other);
      let alert = other.locator('.wishlist-sync-alert');
      await expect(alert).toContainText(`${kind === 'console' ? 'Console' : 'Music'} wish list conflict`);
      await openManager(other);
      alert = other.locator('.wishlist-sync-alert');
      await expect(alert).toContainText('wish list conflict');
      await alert.getByText('Compare proposed and current versions').click();
      await expect(alert).toContainText('First Current');
      await expect(alert).toContainText('First Proposed');

      await beginEdit(page, 'First Current', 'First Changed Again');
      await saveEdit(page);
      await expect(page.locator('.admin-row', { hasText: 'First Changed Again' })).toBeVisible();
      await alert.getByRole('button', { name: 'Keep proposed change' }).click();
      await expect(alert).toContainText('First Changed Again');
      await alert.getByRole('button', { name: 'Keep proposed change' }).click();
      await expect(alert).toHaveCount(0);
      await expect(other.locator('.admin-row', { hasText: 'First Proposed' })).toBeVisible();
      await expect(other.locator('.admin-row', { hasText: 'Second Changed' })).toBeVisible();
    } finally {
      await other.close();
    }
  });
}

test('legacy music changes merge when possible and preserve conflicts', async ({ page, context }) => {
  const items = ['First Original', 'Second Original'].map((title, index) => ({
    wishlistId: `legacy-${index}`, wishlistKind: 'music', id: -index - 1,
    title, category: 'Music', artist: 'Artist', genre: 'Rock',
  }));
  await page.addInitScript(items => localStorage.setItem('ps2-music-wishlist', JSON.stringify(items)), items);
  const oldTab = await context.newPage();
  try {
    await openGameWishlistManager(page);
    await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
    await editTitle(page, 'First Original', 'First New Client');
    await expect(page.locator('.admin-row', { hasText: 'First New Client' })).toBeVisible();
    await oldTab.goto('/');
    await oldTab.evaluate(items => localStorage.setItem('ps2-music-wishlist', JSON.stringify([
      items[0], { ...items[1], title: 'Second Old Client' },
    ])), items);
    await expect(page.locator('.admin-row', { hasText: 'Second Old Client' })).toBeVisible();
    await expect(page.locator('.admin-row', { hasText: 'First New Client' })).toBeVisible();
    await oldTab.evaluate(items => localStorage.setItem('ps2-music-wishlist', JSON.stringify([
      { ...items[0], title: 'First Old Client' }, { ...items[1], title: 'Second Old Client' },
    ])), items);
    const alert = page.locator('.wishlist-sync-alert');
    await expect(alert).toContainText('Music wish list conflict');
    await alert.getByText('Compare proposed and current versions').click();
    await expect(alert).toContainText('First Old Client');
    await expect(alert).toContainText('First New Client');
    await alert.getByRole('button', { name: 'Keep current version' }).click();
    await expect(alert).toHaveCount(0);
    await expect(page.locator('.admin-row', { hasText: 'Second Old Client' })).toBeVisible();
  } finally {
    await oldTab.close();
  }
});

test('unavailable browser locks block local writes without discarding drafts', async ({ page }) => {
  const item = { wishlistId: 'original', wishlistKind: 'music', id: -1, title: 'Original', category: 'Music', genre: 'Rock' };
  await page.addInitScript(item => {
    localStorage.setItem('ps2-music-wishlist', JSON.stringify([item]));
    Object.defineProperty(navigator, 'locks', { value: undefined });
  }, item);
  await openGameWishlistManager(page);
  await expect(page.locator('.wishlist-sync-alert')).toContainText('cross-tab locking and browser storage must be available');
  await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
  await page.locator('.admin-row', { hasText: 'Original' }).getByRole('button', { name: 'Edit' }).click();
  await page.locator('#admin-item-title').fill('Unsaved Draft');
  await page.locator('.admin-form').getByRole('button', { name: 'Save Changes' }).click();
  await expect(page.locator('#admin-item-title')).toHaveValue('Unsaved Draft');
  expect(await page.evaluate(() => localStorage.getItem('ps2-music-wishlist-coordinated-v1'))).toBeNull();
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist') || '[]'))).toEqual([item]);
});

test('malformed coordinated storage is preserved and blocks edits', async ({ page }) => {
  const item = { wishlistId: 'original', wishlistKind: 'music', id: -1, title: 'Original', category: 'Music', genre: 'Rock' };
  await page.addInitScript(item => {
    localStorage.setItem('ps2-music-wishlist', JSON.stringify([item]));
    localStorage.setItem('ps2-music-wishlist-coordinated-v1', '{invalid');
  }, item);
  await openGameWishlistManager(page);
  await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
  await expect(page.locator('.wishlist-sync-alert')).toContainText('Do not clear site data');
  await editTitle(page, 'Original', 'Unsaved Draft');
  await expect(page.locator('.admin-form .admin-error')).toContainText('could not be coordinated or saved');
  await expect(page.locator('#admin-item-title')).toHaveValue('Unsaved Draft');
  expect(await page.evaluate(() => localStorage.getItem('ps2-music-wishlist-coordinated-v1'))).toBe('{invalid');
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist') || '[]'))).toEqual([item]);
});

for (const replacement of ['missing', 'older'] as const) {
  test(`a ${replacement} coordinated document cannot silently replace a loaded list`, async ({ page, context }) => {
    const item = { wishlistId: 'original', wishlistKind: 'music', id: -1, title: 'Original', category: 'Music', genre: 'Rock' };
    await page.addInitScript(item => localStorage.setItem('ps2-music-wishlist', JSON.stringify([item])), item);
    const other = await context.newPage();
    try {
      await openGameWishlistManager(page);
      await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
      const before = await page.evaluate(() => localStorage.getItem('ps2-music-wishlist-coordinated-v1'));
      await editTitle(page, 'Original', 'Newer Version');
      await expect(page.locator('.admin-row', { hasText: 'Newer Version' })).toBeVisible();
      await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1')!)
        .synced.find((entry: { wishlistId: string }) => entry.wishlistId === 'original')?.item?.title)).toBe('Newer Version');
      const newer = await page.evaluate(() => localStorage.getItem('ps2-music-wishlist-coordinated-v1'));
      await other.goto('/');
      await other.evaluate(({ replacement, before }) => {
        if (replacement === 'missing') localStorage.removeItem('ps2-music-wishlist-coordinated-v1');
        else localStorage.setItem('ps2-music-wishlist-coordinated-v1', before!);
      }, { replacement, before });
      await expect(page.locator('.wishlist-sync-alert')).toContainText('could not be coordinated or saved');
      await expect(page.locator('.admin-row', { hasText: 'Newer Version' })).toBeVisible();
      await editTitle(page, 'Newer Version', 'Unsaved Draft');
      await expect(page.locator('.admin-form .admin-error')).toContainText('could not be coordinated or saved');
      await expect(page.locator('#admin-item-title')).toHaveValue('Unsaved Draft');
      await other.evaluate(newer => localStorage.setItem('ps2-music-wishlist-coordinated-v1', newer!), newer);
      await expect(page.locator('.wishlist-sync-alert')).toHaveCount(0);
      await page.locator('.admin-form').getByRole('button', { name: 'Save Changes' }).click();
      await expect(page.locator('.admin-row', { hasText: 'Unsaved Draft' })).toBeVisible();
    } finally {
      await other.close();
    }
  });
}

test('cancelling fetch tools while waiting for a browser lock does not save the result', async ({ page }) => {
  const item = { wishlistId: 'locked-fetch', wishlistKind: 'music', id: -1, title: 'Locked Album', category: 'Music', artist: 'Artist', genre: 'Rock' };
  await page.addInitScript(item => localStorage.setItem('ps2-music-wishlist', JSON.stringify([item])), item);
  await page.route('**/api/media', route => route.fulfill({ json: [] }));
  await page.route('**/api/pricing/music-data', route => route.fulfill({ json: { price_data_json: '{"value":25}' } }));
  await openGameWishlistManager(page);
  await page.evaluate(() => {
    let release = () => {};
    const gate = new Promise<void>(resolve => { release = resolve; });
    Object.assign(window, { releaseWishlistLock: release });
    void navigator.locks.request('ps2-music-wishlist-coordinated-v1-lock', async () => {
      sessionStorage.setItem('wishlist-test-lock-held', 'yes');
      await gate;
    });
  });
  try {
    await expect.poll(() => page.evaluate(() => sessionStorage.getItem('wishlist-test-lock-held'))).toBe('yes');
    await page.locator('.back-to-hub').click();
    await page.locator('.admin-hub-card', { hasText: 'Fetch Tools' }).click();
    const row = page.locator('.fetch-tool-row', { hasText: 'Album Price' });
    await row.getByRole('button', { name: 'Fetch Empty Only' }).click();
    await expect.poll(() => page.evaluate(async () =>
      (await navigator.locks.query()).pending?.some(lock => lock.name === 'ps2-music-wishlist-coordinated-v1-lock'))).toBe(true);
    await page.locator('.fetch-tools-panel').getByRole('button', { name: 'Cancel', exact: true }).click();
    await page.evaluate(() => (window as Window & { releaseWishlistLock: () => void }).releaseWishlistLock());
    await expect(row.locator('.fetch-tool-status')).toHaveText('Stopped at 0/1.');
    expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || 'null').items)).toEqual([item]);
  } finally {
    await page.evaluate(() => (window as Window & { releaseWishlistLock: () => void }).releaseWishlistLock());
  }
});
