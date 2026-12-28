import { test, expect, type Page } from '@playwright/test';

async function openMusicManager(page: Page) {
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await page.locator('.admin-launch').click();
  await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
  await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
}

test('legacy entries sync to another device and offline conflicts remain reviewable', async ({ browser, page, request }) => {
  const token = (await (await request.post('/api/admin/login', {
    data: { password: 'test-admin-password' },
  })).json()).token as string;
  const id = `cross-device-${Date.now()}`;
  const item = { wishlistId: id, wishlistKind: 'music', id: -1, title: 'Legacy Album', category: 'Music', genre: 'Rock' };
  await page.addInitScript(({ item, token }) => {
    localStorage.setItem('ps2-admin-token', token);
    if (!localStorage.getItem('ps2-music-wishlist-coordinated-v1')) {
      localStorage.setItem('ps2-music-wishlist-coordinated-v1', JSON.stringify({
        version: 1, revision: 1, legacySnapshot: null, items: [item], conflicts: [],
      }));
    }
  }, { item, token });
  await page.goto('/');
  await expect.poll(async () => (await (await request.get('/api/wishlist/synced/music')).json())
    .find((entry: { wishlistId: string }) => entry.wishlistId === id)?.revision).toBe(1);
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1')!).version)).toBe(2);

  const otherContext = await browser.newContext({ baseURL: 'http://127.0.0.1:14765' });
  try {
    await otherContext.addInitScript(token => localStorage.setItem('ps2-admin-token', token), token);
    const other = await otherContext.newPage();
    await other.goto('/');
    await expect.poll(() => other.evaluate(id => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1')!)
      .synced.find((entry: { wishlistId: string }) => entry.wishlistId === id)?.revision, id)).toBe(1);
    await openMusicManager(other);
    await otherContext.route('**/api/wishlist/synced/music/changes', route => route.abort());
    await other.locator('.admin-row', { hasText: 'Legacy Album' }).getByRole('button', { name: 'Edit' }).click();
    await other.locator('#admin-item-title').fill('Offline Album');
    await other.locator('.admin-form').getByRole('button', { name: 'Save Changes' }).click();
    await expect(other.locator('.wishlist-sync-alert')).toContainText('could not be synced');

    const server = await request.post('/api/wishlist/synced/music/changes', {
      headers: { Authorization: `Bearer ${token}` },
      data: { wishlistId: id, baseRevision: 1, item: { ...item, title: 'Server Album' } },
    });
    expect(server.status()).toBe(200);
    await otherContext.unroute('**/api/wishlist/synced/music/changes');
    await other.getByRole('button', { name: 'Retry music wish list sync' }).click();
    const alert = other.locator('.wishlist-sync-alert');
    await expect(alert).toContainText('Music server wish list conflict');
    await alert.getByText('Compare local and server versions').click();
    await expect(alert).toContainText('Offline Album');
    await expect(alert).toContainText('Server Album');
    const records = await (await request.get('/api/wishlist/synced/music')).json();
    await otherContext.route('**/api/wishlist/synced/music', route => route.fulfill({
      json: records.map((entry: { wishlistId: string }) =>
        entry.wishlistId === id ? { wishlistId: id, revision: 1, item } : entry),
    }));
    await other.evaluate(() => window.dispatchEvent(new Event('online')));
    await expect(alert).toContainText('could not be synced');
    expect(await other.evaluate(id => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1')!)
      .serverConflicts.find((entry: { wishlistId: string }) => entry.wishlistId === id).serverRevision, id)).toBe(2);
    await otherContext.unroute('**/api/wishlist/synced/music');
    await alert.getByRole('button', { name: 'Retry music wish list sync' }).click();
    await expect(alert).not.toContainText('could not be synced');
    await other.reload();
    await openMusicManager(other);
    await expect(alert).toContainText('Music server wish list conflict');
    await alert.getByRole('button', { name: 'Keep local change' }).click();
    await expect.poll(async () => (await (await request.get('/api/wishlist/synced/music')).json())
      .find((entry: { wishlistId: string }) => entry.wishlistId === id)?.item?.title).toBe('Offline Album');

    const current = (await (await request.get('/api/wishlist/synced/music')).json())
      .find((entry: { wishlistId: string }) => entry.wishlistId === id);
    expect((await request.post('/api/wishlist/synced/music/changes', {
      headers: { Authorization: `Bearer ${token}` },
      data: { wishlistId: id, baseRevision: current.revision, item: null },
    })).status()).toBe(200);
  } finally {
    await otherContext.close();
  }
});

test('a stale console list cannot resurrect an item deleted on the server', async ({ page, request }) => {
  const token = (await (await request.post('/api/admin/login', {
    data: { password: 'test-admin-password' },
  })).json()).token as string;
  const id = `deleted-console-${Date.now()}`;
  const item = { wishlistId: id, wishlistKind: 'console', name: 'Deleted Console' };
  const headers = { Authorization: `Bearer ${token}` };
  const endpoint = '/api/wishlist/synced/console/changes';
  expect((await request.post(endpoint, { headers, data: { wishlistId: id, baseRevision: 0, item } })).status()).toBe(200);
  expect((await request.post(endpoint, { headers, data: { wishlistId: id, baseRevision: 1, item: null } })).status()).toBe(200);
  await page.addInitScript(({ item, token }) => {
    localStorage.setItem('ps2-admin-token', token);
    localStorage.setItem('ps2-console-wishlist', JSON.stringify([item]));
  }, { item, token });
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await page.locator('.admin-launch').click();
  const alert = page.locator('.wishlist-sync-alert');
  await expect(alert).toContainText('Console server wish list conflict');
  await alert.getByRole('button', { name: 'Use server version' }).click();
  await expect.poll(() => page.evaluate(id => {
    const stored = JSON.parse(localStorage.getItem('ps2-console-wishlist-coordinated-v1')!);
    return {
      item: stored.items.find((entry: { wishlistId: string }) => entry.wishlistId === id) ?? null,
      revision: stored.synced.find((entry: { wishlistId: string }) => entry.wishlistId === id)?.revision,
    };
  }, id)).toEqual({ item: null, revision: 2 });
  const record = (await (await request.get('/api/wishlist/synced/console')).json())
    .find((entry: { wishlistId: string }) => entry.wishlistId === id);
  expect(record).toMatchObject({ revision: 2, item: null });
});

test('a deletion in a legacy coordinated document is retained for review', async ({ page, request }) => {
  const token = (await (await request.post('/api/admin/login', {
    data: { password: 'test-admin-password' },
  })).json()).token as string;
  const id = `legacy-deletion-${Date.now()}`;
  const item = { wishlistId: id, wishlistKind: 'console', name: 'Locally Deleted Console' };
  const endpoint = '/api/wishlist/synced/console/changes';
  const headers = { Authorization: `Bearer ${token}` };
  expect((await request.post(endpoint, { headers, data: { wishlistId: id, baseRevision: 0, item } })).status()).toBe(200);
  await page.addInitScript(({ item, token }) => {
    const legacy = JSON.stringify([item]);
    localStorage.setItem('ps2-admin-token', token);
    localStorage.setItem('ps2-console-wishlist', legacy);
    localStorage.setItem('ps2-console-wishlist-coordinated-v1', JSON.stringify({
      version: 1, revision: 2, legacySnapshot: legacy, items: [], conflicts: [],
    }));
  }, { item, token });
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await page.locator('.admin-launch').click();
  const alert = page.locator('.wishlist-sync-alert');
  await expect(alert).toContainText('Console server wish list conflict');
  await alert.getByText('Compare local and server versions').click();
  await expect(alert).toContainText('Locally Deleted Console');
  await alert.getByRole('button', { name: 'Keep local change' }).click();
  await expect.poll(async () => (await (await request.get('/api/wishlist/synced/console')).json())
    .find((entry: { wishlistId: string }) => entry.wishlistId === id)?.item).toBeNull();
});

test('equivalent legacy data with different field order does not conflict', async ({ page, request }) => {
  const token = (await (await request.post('/api/admin/login', {
    data: { password: 'test-admin-password' },
  })).json()).token as string;
  const id = `field-order-${Date.now()}`;
  const item = { wishlistId: id, wishlistKind: 'console', name: 'Same Console' };
  const endpoint = '/api/wishlist/synced/console/changes';
  const headers = { Authorization: `Bearer ${token}` };
  expect((await request.post(endpoint, { headers, data: { wishlistId: id, baseRevision: 0, item } })).status()).toBe(200);
  await page.addInitScript(({ id, token }) => {
    localStorage.setItem('ps2-admin-token', token);
    localStorage.setItem('ps2-console-wishlist', JSON.stringify([{
      name: 'Same Console', wishlistKind: 'console', wishlistId: id,
    }]));
  }, { id, token });
  await page.goto('/');
  await expect.poll(() => page.evaluate(id => {
    const stored = JSON.parse(localStorage.getItem('ps2-console-wishlist-coordinated-v1')!);
    return stored.synced.find((entry: { wishlistId: string }) => entry.wishlistId === id)?.revision;
  }, id)).toBe(1);
  expect(await page.evaluate(id => JSON.parse(localStorage.getItem('ps2-console-wishlist-coordinated-v1')!)
    .serverConflicts.some((entry: { wishlistId: string }) => entry.wishlistId === id), id)).toBe(false);
  expect((await request.post(endpoint, { headers, data: { wishlistId: id, baseRevision: 1, item: null } })).status()).toBe(200);
});

test('a deletion during the first in-flight sync is not lost', async ({ context, page, request }) => {
  const token = (await (await request.post('/api/admin/login', {
    data: { password: 'test-admin-password' },
  })).json()).token as string;
  const id = `inflight-delete-${Date.now()}`;
  const item = { wishlistId: id, wishlistKind: 'music', id: -1, title: 'Transient Album', category: 'Music', genre: 'Rock' };
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  let intercepted = () => {};
  const sent = new Promise<void>(resolve => { intercepted = resolve; });
  await context.route('**/api/wishlist/synced/music/changes', async route => {
    const change = route.request().postDataJSON();
    if (change.wishlistId === id && change.item !== null) {
      intercepted();
      await gate;
    }
    await route.continue();
  });
  await page.addInitScript(({ item, token }) => {
    localStorage.setItem('ps2-admin-token', token);
    localStorage.setItem('ps2-music-wishlist', JSON.stringify([item]));
  }, { item, token });
  try {
    await page.goto('/');
    await sent;
    const other = await context.newPage();
    await other.goto('/');
    await other.evaluate(async item => {
      const { createLocalWishlistStore } = await import('/src/localWishlist.ts');
      const store = createLocalWishlistStore('ps2-music-wishlist', value => value as (typeof item)[]);
      await store.change({ wishlistId: item.wishlistId, base: item, proposed: null });
    }, item);
    release();
    await expect.poll(async () => (await (await request.get('/api/wishlist/synced/music')).json())
      .find((entry: { wishlistId: string }) => entry.wishlistId === id)?.item).toBeNull();
    await expect.poll(async () => (await (await request.get('/api/wishlist/synced/music')).json())
      .find((entry: { wishlistId: string }) => entry.wishlistId === id)?.revision).toBe(2);
  } finally {
    release();
  }
});
