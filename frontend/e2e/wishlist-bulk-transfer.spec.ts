import { test, expect } from '@playwright/test';
import { mockSyncedWishlists } from './mock-synced-wishlists';

test.beforeEach(async ({ context }) => {
  await mockSyncedWishlists(context);
});

for (const section of ['console', 'games', 'music'] as const) {
  test(`bulk ${section} transfer keeps failed items with duplicate names`, async ({ page }) => {
    const key = `ps2-${section === 'games' ? 'game' : section}-wishlist`;
    const items = section === 'console'
      ? [
          { wishlistId: 'success', wishlistKind: 'console', id: 'one', name: 'Same Name', shortName: 'ONE', logo: 'ONE' },
          { wishlistId: 'failed', wishlistKind: 'console', id: 'two', name: 'Same Name', shortName: 'TWO', logo: 'TWO' },
        ]
      : [
          { wishlistId: 'success', wishlistKind: section, id: -1, title: 'Same Name', category: section === 'games' ? 'Games' : 'Music', platform: 'PlayStation 2', artist: 'First Artist', genre: 'Action', rating: 'E', star_rating: 4, price_data_json: '{"value":25}', price_last_fetched_at: '2025-02-03T04:05:06Z' },
          { wishlistId: 'failed', wishlistKind: section, id: -2, title: 'Same Name', category: section === 'games' ? 'Games' : 'Music', platform: 'PlayStation 3', artist: 'Second Artist', genre: 'Action' },
        ];
    await page.addInitScript(({ key, items }) => localStorage.setItem(key, JSON.stringify(items)), { key, items });
    await page.route('**/api/wishlist/games', route => route.fulfill({ json: [] }));
    await page.route('**/api/wishlist/games/changes/apply', route => route.fulfill({ json: { status: 'applied', item: null } }));

    let attempts = 0;
    let releaseFirst = () => {};
    const firstGate = new Promise<void>(resolve => { releaseFirst = resolve; });
    const target = section === 'console' ? '**/api/wishlist/transfers/console' : '**/api/wishlist/transfers/media';
    await page.route(target, async route => {
      if (route.request().method() !== 'POST') {
        await route.continue();
        return;
      }

      attempts += 1;
      if (attempts === 1) {
        if (section !== 'console') {
          expect(route.request().postDataJSON().item).toMatchObject({
            platform: 'PlayStation 2', rating: 'E', star_rating: 4,
            price_data_json: '{"value":25}', price_last_fetched_at: '2025-02-03T04:05:06Z',
          });
        }
        await firstGate;
        await route.fulfill({ json: { id: section === 'console' ? 'one' : 101 } });
      } else {
        await route.fulfill({ status: 422, json: { detail: 'Transfer failed' } });
      }
    });

    try {
      const wishlistLoaded = page.waitForResponse('**/api/wishlist/games');
      await page.goto('/');
      await wishlistLoaded;
      await page.locator('.boot-screen').press('Space');
      await page.getByRole('button', { name: 'Games', exact: true }).click();
      await page.locator('.admin-launch').click();
      await page.locator('#admin-password').fill('test-admin-password');
      await page.getByRole('button', { name: 'Log In' }).click();
      await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
      await page.locator('.admin-subtabs').getByRole('button', {
        name: section === 'console' ? 'Consoles' : section === 'games' ? 'Games' : 'Music',
        exact: true,
      }).click();

      const transfer = page.locator('.bulk-add-button');
      await transfer.click();
      await expect.poll(() => attempts).toBe(1);
      await expect(transfer).toBeDisabled();
      await expect(page.locator('.bulk-add-toggle')).toBeDisabled();
      const syncRequest = section === 'games' ? page.waitForRequest('**/api/wishlist/games/changes/apply') : null;
      releaseFirst();
      await expect(page.locator('.bulk-add-status')).toContainText('Complete: 1 succeeded, 1 failed.');
      await expect.poll(() => page.evaluate(({ key, section }) => {
        const stored = JSON.parse(localStorage.getItem(section === 'games' ? key : `${key}-coordinated-v1`) || 'null');
        return (section === 'games' ? stored : stored.items).map((item: { wishlistId: string }) => item.wishlistId);
      }, { key, section })).toEqual(['failed']);
      if (syncRequest) {
        expect((await syncRequest).postDataJSON()).toMatchObject({ wishlistId: 'success', item: null });
      }
      expect(attempts).toBe(2);
    } finally {
      releaseFirst();
    }
  });
}

for (const section of ['console', 'games', 'music'] as const) {
  test(`bulk ${section} transfer retains entries edited during the request`, async ({ page }) => {
    const key = `ps2-${section === 'games' ? 'game' : section}-wishlist`;
    const item = section === 'console'
      ? { wishlistId: 'changing', wishlistKind: 'console', id: 'one', name: 'Original', shortName: 'ONE', logo: 'ONE' }
      : { wishlistId: 'changing', wishlistKind: section, id: -1, title: 'Original', category: section === 'games' ? 'Games' : 'Music', platform: 'PlayStation 2', genre: 'Action', artist: 'Artist' };
    await page.addInitScript(({ key, item }) => localStorage.setItem(key, JSON.stringify([item])), { key, item });
    await page.route('**/api/wishlist/games', route => route.fulfill({ json: [] }));
    let deleteRequests = 0;
    await page.route('**/api/wishlist/games/changes/apply', route => {
      const change = route.request().postDataJSON();
      if (change.item === null) deleteRequests += 1;
      return route.fulfill({ json: { status: 'applied', item: change.item } });
    });
    let release = () => {};
    let attempts = 0;
    const gate = new Promise<void>(resolve => { release = resolve; });
    await page.route(section === 'console' ? '**/api/wishlist/transfers/console' : '**/api/wishlist/transfers/media', async route => {
      if (route.request().method() !== 'POST') {
        await route.continue();
        return;
      }
      attempts += 1;
      await gate;
      await route.fulfill({ json: { id: section === 'console' ? 'one' : 101 } });
    });

    try {
      const wishlistLoaded = page.waitForResponse('**/api/wishlist/games');
      await page.goto('/');
      await wishlistLoaded;
      await page.locator('.boot-screen').press('Space');
      await page.getByRole('button', { name: 'Games', exact: true }).click();
      await page.locator('.admin-launch').click();
      await page.locator('#admin-password').fill('test-admin-password');
      await page.getByRole('button', { name: 'Log In' }).click();
      await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
      await page.locator('.admin-subtabs').getByRole('button', {
        name: section === 'console' ? 'Consoles' : section === 'games' ? 'Games' : 'Music',
        exact: true,
      }).click();
      await page.locator('.bulk-add-button').click();
      await expect.poll(() => attempts).toBe(1);
      await page.locator('.admin-row', { hasText: 'Original' }).getByRole('button', { name: 'Edit' }).click();
      await page.locator(section === 'console' ? '#wishlist-console-name' : '#admin-item-title').fill('Edited');
      await page.locator('.admin-form').getByRole('button', {
        name: section === 'console' ? 'Save Wish List Item' : 'Save Changes',
      }).click();
      await expect(page.locator('.admin-row', { hasText: 'Edited' })).toBeVisible();
      release();
      await expect(page.locator('.bulk-add-status')).toContainText(
        '1 item remains on the wish list because of changes; review the library before retrying.',
      );
      const stored = await page.evaluate(({ key, section }) => {
        const value = JSON.parse(localStorage.getItem(section === 'games' ? key : `${key}-coordinated-v1`) || 'null');
        return section === 'games' ? value : value.items;
      }, { key, section });
      expect(stored).toHaveLength(1);
      expect(section === 'console' ? stored[0].name : stored[0].title).toBe('Edited');
      expect(deleteRequests).toBe(0);
      await page.locator('.bulk-add-button').click();
      await expect(page.locator('.bulk-add-status')).toContainText(
        '1 item was already added in this tab; review the library before retrying.',
      );
      expect(attempts).toBe(1);
    } finally {
      release();
    }
  });
}

for (const section of ['console', 'music'] as const) {
  for (const mode of ['individual', 'bulk'] as const) {
    test(`${mode} ${section} transfer does not overwrite another tab's edits`, async ({ page, context }) => {
      const key = `ps2-${section}-wishlist`;
      const item = section === 'console'
        ? { wishlistId: 'changing', wishlistKind: 'console', id: 'one', name: 'Original', shortName: 'ONE', logo: 'ONE' }
        : { wishlistId: 'changing', wishlistKind: 'music', id: -1, title: 'Original', category: 'Music', genre: 'Rock', artist: 'Artist' };
      await page.addInitScript(({ key, item }) => localStorage.setItem(key, JSON.stringify([item])), { key, item });
      let release = () => {};
      let attempts = 0;
      const gate = new Promise<void>(resolve => { release = resolve; });
      await page.route(section === 'console' ? '**/api/wishlist/transfers/console' : '**/api/wishlist/transfers/media', async route => {
        if (route.request().method() !== 'POST') {
          await route.continue();
          return;
        }
        attempts += 1;
        await gate;
        await route.fulfill({ json: { id: section === 'console' ? 'one' : 101 } });
      });

      const other = await context.newPage();
      try {
        await page.goto('/');
        await page.locator('.boot-screen').press('Space');
        await page.getByRole('button', { name: mode === 'individual' && section === 'music' ? 'Music' : 'Games', exact: true }).click();
        await page.locator('.admin-launch').click();
        await page.locator('#admin-password').fill('test-admin-password');
        await page.getByRole('button', { name: 'Log In' }).click();
        if (mode === 'individual') {
          await page.locator('.admin-panel .popup-close').click();
          await page.getByRole('button', { name: section === 'console' ? 'Show Console Wish List' : 'Show Music Wish List' }).click();
          await page.getByRole('button', { name: section === 'console' ? 'Select Original' : 'Open Original' }).click();
        } else {
          await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
          await page.locator('.admin-subtabs').getByRole('button', {
            name: section === 'console' ? 'Consoles' : 'Music', exact: true,
          }).click();
        }

        await other.goto('/');
        await other.locator('.boot-screen').press('Space');
        await other.getByRole('button', { name: 'Games', exact: true }).click();
        await other.locator('.admin-launch').click();
        await other.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
        await other.locator('.admin-subtabs').getByRole('button', {
          name: section === 'console' ? 'Consoles' : 'Music', exact: true,
        }).click();

        await (mode === 'individual'
          ? page.locator('.details-screen').getByRole('button', { name: 'Add to Library' })
          : page.locator('.bulk-add-button')).click();
        await expect.poll(() => attempts).toBe(1);
        await other.locator('.admin-row', { hasText: 'Original' }).getByRole('button', { name: 'Edit' }).click();
        await other.locator(section === 'console' ? '#wishlist-console-name' : '#admin-item-title').fill('Edited Elsewhere');
        await other.locator('.admin-form').getByRole('button', {
          name: section === 'console' ? 'Save Wish List Item' : 'Save Changes',
        }).click();
        await expect(other.locator('.admin-row', { hasText: 'Edited Elsewhere' })).toBeVisible();
        release();
        if (mode === 'individual') {
          await expect(page.locator('.details-screen').getByRole('alert')).toHaveText(
            'Added to the library, but the wish list changed during the transfer. Review it and the library before retrying.',
          );
          await expect(page.locator('.details-screen').getByRole('button', { name: 'Add to Library' })).toBeDisabled();
        } else {
          await expect(page.locator('.bulk-add-status')).toContainText(
            '1 item remains on the wish list because of changes; review the library before retrying.',
          );
          await page.locator('.bulk-add-button').click();
          await expect(page.locator('.bulk-add-status')).toContainText(
            '1 item was already added in this tab; review the library before retrying.',
          );
          expect(attempts).toBe(1);
          if (section === 'console') {
            await page.locator('.admin-panel .popup-close').click();
            await page.getByRole('button', { name: 'Show Console Wish List' }).click();
            await page.getByRole('button', { name: 'Select Edited Elsewhere' }).click();
            await expect(page.locator('.details-screen').getByRole('status')).toHaveText(
              'Already added in this tab. Review the library before retrying.',
            );
            await expect(page.locator('.details-screen').getByRole('button', { name: 'Add to Library' })).toBeDisabled();
          }
        }
        const stored = await page.evaluate(key => JSON.parse(localStorage.getItem(`${key}-coordinated-v1`) || 'null').items, key);
        expect(stored).toHaveLength(1);
        expect(section === 'console' ? stored[0].name : stored[0].title).toBe('Edited Elsewhere');
      } finally {
        release();
        await other.close();
      }
    });
  }
}

test('individual game transfer does not delete a newer server version', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const id = 'individual-transfer-conflict';
  const original = { title: 'Transfer Original Game', category: 'Games', platform: 'PlayStation 2', genre: 'Action' };
  expect((await page.request.post(`/api/wishlist/games/${id}`, { headers, data: original })).ok()).toBeTruthy();
  let release = () => {};
  let attempts = 0;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/wishlist/transfers/media', async route => {
    if (route.request().method() !== 'POST') {
      await route.continue();
      return;
    }
    attempts += 1;
    await gate;
    await route.fulfill({ json: { id: 101 } });
  });
  try {
    const wishlistLoaded = page.waitForResponse('**/api/wishlist/games');
    await page.goto('/');
    await wishlistLoaded;
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-panel .popup-close').click();
    await page.getByRole('button', { name: 'Select PlayStation 2' }).click();
    await page.getByRole('button', { name: 'Show Game Wish List' }).click();
    await page.getByRole('button', { name: 'Open Transfer Original Game' }).click();
    await page.getByRole('button', { name: 'Add to Library', exact: true }).click();
    await expect.poll(() => attempts).toBe(1);
    expect((await page.request.post(`/api/wishlist/games/${id}`, {
      headers, data: { ...original, title: 'Edited On Server' },
    })).ok()).toBeTruthy();
    const conflictResponse = page.waitForResponse(response =>
      response.url().endsWith('/api/wishlist/games/changes/apply') && response.status() === 409);
    release();
    await conflictResponse;
    await expect(page.locator('.wishlist-sync-banner')).toContainText('Game wish list needs attention');
    const items = await (await page.request.get('/api/wishlist/games')).json();
    expect(items.find((entry: { wishlistId: string }) => entry.wishlistId === id).title).toBe('Edited On Server');
  } finally {
    release();
    await page.request.delete(`/api/wishlist/games/${id}`, { headers });
  }
});

test('bulk retry skips a confirmed transfer but retries a failed item', async ({ page }) => {
  const items = ['First Album', 'Second Album'].map((title, index) => ({
    wishlistId: String(index), wishlistKind: 'music', id: -index - 1,
    title, category: 'Music', artist: 'Artist', genre: 'Rock',
  }));
  await page.addInitScript(items => localStorage.setItem('ps2-music-wishlist', JSON.stringify(items)), items);
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  const attempts: string[] = [];
  await page.route('**/api/wishlist/transfers/media', async route => {
    if (route.request().method() !== 'POST') {
      await route.continue();
      return;
    }
    attempts.push(route.request().postDataJSON().item.title);
    if (attempts.length === 1) await gate;
    await route.fulfill(attempts.length === 2
      ? { status: 422, json: { detail: 'Transfer failed' } }
      : { json: { id: 101 } });
  });
  try {
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
    await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
    await page.locator('.bulk-add-button').click();
    await expect.poll(() => attempts.length).toBe(1);
    await page.locator('.admin-row', { hasText: 'First Album' }).getByRole('button', { name: 'Edit' }).click();
    await page.locator('#admin-item-title').fill('Edited First Album');
    await page.locator('.admin-form').getByRole('button', { name: 'Save Changes' }).click();
    release();
    await expect(page.locator('.bulk-add-status')).toContainText('Complete: 1 succeeded, 1 failed.');
    await page.locator('.bulk-add-button').click();
    await expect(page.locator('.bulk-add-status')).toContainText('1 already added in this tab; review the library before retrying.');
    expect(attempts).toEqual(['First Album', 'Second Album', 'Second Album']);
    expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || 'null').items
      .map((item: { title: string }) => item.title))).toEqual(['Edited First Album']);
  } finally {
    release();
  }
});

for (const mode of ['individual', 'bulk'] as const) {
  test(`${mode} media transfer cannot duplicate after a lost response and reload`, async ({ page, browserName }) => {
    const item = {
      id: -10, wishlistId: `lost-response-${mode}-${browserName}`, wishlistKind: 'music',
      title: `Lost Response ${mode} Album`, category: 'Music', genre: 'Rock',
      artist: 'Artist', price_data_json: '{}',
    };
    await page.addInitScript(item => localStorage.setItem('ps2-music-wishlist', JSON.stringify([item])), item);
    const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
    const headers = { Authorization: `Bearer ${(await login.json()).token}` };
    let createdId: number | undefined;
    let attempts = 0;
    await page.route('**/api/wishlist/transfers/media', async route => {
      attempts += 1;
      if (attempts === 1) {
        const response = await route.fetch();
        expect(response.ok()).toBeTruthy();
        createdId = (await response.json()).id;
        await route.abort();
      } else {
        await route.continue();
      }
    });

    async function openTransfer() {
      await page.locator('.boot-screen').press('Space');
      await page.getByRole('button', { name: mode === 'individual' ? 'Music' : 'Games', exact: true }).click();
      await page.locator('.admin-launch').click();
      if (await page.locator('#admin-password').isVisible()) {
        await page.locator('#admin-password').fill('test-admin-password');
        await page.getByRole('button', { name: 'Log In' }).click();
      }
      if (mode === 'individual') {
        await page.locator('.admin-panel .popup-close').click();
        await page.getByRole('button', { name: 'Show Music Wish List' }).click();
        await page.getByRole('button', { name: `Open ${item.title}` }).click();
      } else {
        await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
        await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
      }
    }

    try {
      await page.goto('/');
      await openTransfer();
      const transferButton = () => mode === 'individual'
        ? page.locator('.details-screen').getByRole('button', { name: 'Add to Library' })
        : page.locator('.bulk-add-button');
      await transferButton().click();
      await expect(mode === 'individual' ? page.locator('.details-screen').getByRole('alert') : page.locator('.bulk-add-status'))
        .toContainText(mode === 'individual' ? 'Could not confirm the transfer' : 'unconfirmed');
      await page.reload();
      await openTransfer();
      await transferButton().click();
      await expect(mode === 'individual' ? page.locator('.details-screen').getByRole('alert') : page.locator('.bulk-add-status'))
        .toContainText(mode === 'individual' ? 'already transferred' : 'Already transferred');
      const items = await (await page.request.get('/api/media', { params: { search: item.title } })).json();
      expect(items).toHaveLength(1);
      expect(items[0].id).toBe(createdId);
      expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || 'null').items)).toHaveLength(1);
      expect(attempts).toBe(2);
    } finally {
      if (createdId !== undefined) await page.request.delete(`/api/media/${createdId}`, { headers });
    }
  });
}

for (const mode of ['individual', 'bulk'] as const) {
  test(`${mode} console transfer cannot duplicate after a lost response and reload`, async ({ page, browserName }) => {
    const item = {
      id: `lost-console-${mode}-${browserName}`, wishlistId: `lost-console-${mode}-${browserName}`, wishlistKind: 'console',
      name: `Lost Console ${mode}`, shortName: 'LST', logo: 'LST',
      caseType: 'cartridge', appearancePreset: 'custom-preset',
    };
    await page.addInitScript(item => localStorage.setItem('ps2-console-wishlist', JSON.stringify([item])), item);
    const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
    const headers = { Authorization: `Bearer ${(await login.json()).token}` };
    let createdId: string | undefined;
    let attempts = 0;
    await page.route('**/api/wishlist/transfers/console', async route => {
      attempts += 1;
      if (attempts === 1) {
        const response = await route.fetch();
        expect(response.ok()).toBeTruthy();
        createdId = (await response.json()).id;
        await route.abort();
      } else {
        await route.continue();
      }
    });

    async function openTransfer() {
      await page.locator('.boot-screen').press('Space');
      await page.getByRole('button', { name: 'Games', exact: true }).click();
      await page.locator('.admin-launch').click();
      if (await page.locator('#admin-password').isVisible()) {
        await page.locator('#admin-password').fill('test-admin-password');
        await page.getByRole('button', { name: 'Log In' }).click();
      }
      if (mode === 'individual') {
        await page.locator('.admin-panel .popup-close').click();
        await page.getByRole('button', { name: 'Show Console Wish List' }).click();
        await page.getByRole('button', { name: `Select ${item.name}` }).click();
      } else {
        await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
        await page.locator('.admin-subtabs').getByRole('button', { name: 'Consoles', exact: true }).click();
      }
    }

    try {
      await page.goto('/');
      await openTransfer();
      const transferButton = () => mode === 'individual'
        ? page.locator('.details-screen').getByRole('button', { name: 'Add to Library' })
        : page.locator('.bulk-add-button');
      await transferButton().click();
      await expect(mode === 'individual' ? page.locator('.details-screen').getByRole('alert') : page.locator('.bulk-add-status'))
        .toContainText(mode === 'individual' ? 'Could not confirm the transfer' : 'unconfirmed');
      await page.reload();
      await openTransfer();
      await transferButton().click();
      await expect(mode === 'individual' ? page.locator('.details-screen').getByRole('alert') : page.locator('.bulk-add-status'))
        .toContainText(mode === 'individual' ? 'may already be transferred' : 'Already transferred');
      const systems = await (await page.request.get('/api/systems')).json();
      const created = systems.filter((system: { id: string }) => system.id === item.id);
      expect(created).toHaveLength(1);
      expect(created[0]).toMatchObject({ caseType: 'cartridge', appearancePreset: 'custom-preset' });
      expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-console-wishlist-coordinated-v1') || 'null').items)).toHaveLength(1);
      expect(attempts).toBe(2);
    } finally {
      if (createdId !== undefined) await page.request.delete(`/api/systems/${createdId}`, { headers });
    }
  });
}

for (const kind of ['console', 'music'] as const) {
  test(`${kind} transfers do not fall back to an older server endpoint`, async ({ page }) => {
    const item = kind === 'console'
      ? { id: 'old-server', wishlistId: 'old-server', wishlistKind: 'console', name: 'Old Server Console', shortName: 'OLD', logo: 'OLD' }
      : { id: -1, wishlistId: 'old-server', wishlistKind: 'music', title: 'Old Server Album', category: 'Music', genre: 'Rock' };
    await page.addInitScript(({ kind, item }) => localStorage.setItem(`ps2-${kind}-wishlist`, JSON.stringify([item])), { kind, item });
    let oldEndpointPosts = 0;
    await page.route(`**/api/wishlist/transfers/${kind === 'console' ? 'console' : 'media'}`, route => route.fulfill({ status: 404 }));
    await page.route(kind === 'console' ? '**/api/systems' : '**/api/media', async route => {
      if (route.request().method() === 'POST') oldEndpointPosts += 1;
      await route.continue();
    });
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: kind === 'console' ? 'Games' : 'Music', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-panel .popup-close').click();
    await page.getByRole('button', { name: kind === 'console' ? 'Show Console Wish List' : 'Show Music Wish List' }).click();
    await page.getByRole('button', { name: kind === 'console' ? 'Select Old Server Console' : 'Open Old Server Album' }).click();
    await page.locator('.details-screen').getByRole('button', { name: 'Add to Library' }).click();
    await expect(page.locator('.details-screen').getByRole('alert')).toContainText('update the server before retrying');
    expect(oldEndpointPosts).toBe(0);
  });
}

for (const mode of ['individual', 'bulk'] as const) {
  test(`${mode} console transfer explains a duplicate system name`, async ({ page }) => {
    const item = {
      id: 'alternate-id', wishlistId: 'duplicate-name', wishlistKind: 'console',
      name: 'Existing System', shortName: 'SYS', logo: 'SYS',
    };
    await page.addInitScript(item => localStorage.setItem('ps2-console-wishlist', JSON.stringify([item])), item);
    await page.route('**/api/wishlist/transfers/console', route =>
      route.fulfill({ status: 409, json: { detail: 'System name already exists' } }));
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    if (mode === 'individual') {
      await page.locator('.admin-panel .popup-close').click();
      await page.getByRole('button', { name: 'Show Console Wish List' }).click();
      await page.getByRole('button', { name: 'Select Existing System' }).click();
      await page.locator('.details-screen').getByRole('button', { name: 'Add to Library' }).click();
      await expect(page.locator('.details-screen').getByRole('alert')).toContainText('system name or ID already exists');
    } else {
      await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
      await page.locator('.admin-subtabs').getByRole('button', { name: 'Consoles', exact: true }).click();
      await page.locator('.bulk-add-button').click();
      await expect(page.locator('.bulk-add-status')).toContainText('system name or ID exists');
    }
    expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-console-wishlist-coordinated-v1') || 'null').items)).toEqual([item]);
  });
}

for (const mode of ['individual', 'bulk'] as const) {
  test(`${mode} media transfer retains the wish list when the response is invalid`, async ({ page }) => {
    const item = {
      id: -1, wishlistId: `invalid-${mode}`, wishlistKind: 'music',
      title: 'Invalid Response Album', category: 'Music', genre: 'Rock',
    };
    await page.addInitScript(item => localStorage.setItem('ps2-music-wishlist', JSON.stringify([item])), item);
    await page.route('**/api/wishlist/transfers/media', route => route.fulfill({ json: { status: 'ok' } }));
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: mode === 'individual' ? 'Music' : 'Games', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    if (mode === 'individual') {
      await page.locator('.admin-panel .popup-close').click();
      await page.getByRole('button', { name: 'Show Music Wish List' }).click();
      await page.getByRole('button', { name: 'Open Invalid Response Album' }).click();
      await page.locator('.details-screen').getByRole('button', { name: 'Add to Library' }).click();
      await expect(page.locator('.details-screen').getByRole('alert')).toContainText('Could not confirm the transfer');
    } else {
      await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
      await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
      await page.locator('.bulk-add-button').click();
      await expect(page.locator('.bulk-add-status')).toContainText('1 transfer result is unconfirmed');
    }
    expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || 'null').items)).toEqual([item]);
  });
}

for (const mode of ['individual', 'bulk'] as const) {
  test(`${mode} console transfer retains the wish list when the response is invalid`, async ({ page }) => {
    const item = {
      id: 'invalid-response', wishlistId: `invalid-${mode}`, wishlistKind: 'console',
      name: 'Invalid Response Console', shortName: 'INV', logo: 'INV',
    };
    await page.addInitScript(item => localStorage.setItem('ps2-console-wishlist', JSON.stringify([item])), item);
    await page.route('**/api/wishlist/transfers/console', route => route.fulfill({ json: { status: 'ok' } }));
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    if (mode === 'individual') {
      await page.locator('.admin-panel .popup-close').click();
      await page.getByRole('button', { name: 'Show Console Wish List' }).click();
      await page.getByRole('button', { name: 'Select Invalid Response Console' }).click();
      await page.locator('.details-screen').getByRole('button', { name: 'Add to Library' }).click();
      await expect(page.locator('.details-screen').getByRole('alert')).toContainText('Could not confirm the transfer');
    } else {
      await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
      await page.locator('.admin-subtabs').getByRole('button', { name: 'Consoles', exact: true }).click();
      await page.locator('.bulk-add-button').click();
      await expect(page.locator('.bulk-add-status')).toContainText('1 transfer result is unconfirmed');
    }
    expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-console-wishlist-coordinated-v1') || 'null').items)).toEqual([item]);
  });
}

for (const mode of ['individual', 'bulk'] as const) {
  test(`${mode} music transfer persists wish-list metadata and saved pricing`, async ({ page, browserName }) => {
    const price = '{"average":{"standard":{"value":25}}}';
    const item = {
      id: -10, wishlistId: `transfer-${mode}-${browserName}`, wishlistKind: 'music',
      title: `Transfer ${mode} Album`, category: 'Music', platform: 'CD', genre: 'Rock',
      genres: 'Rock, Pop', year_released: 2001, release_date: null, rating: 'E',
      players: 2, cooperative: 'Yes', artist: 'Artist', publisher: 'Label',
      format: 'CD', region: 'US', cover_image: null, spine_image: null, disc_image: null,
      tags: 'favorite', notes: 'notes', star_rating: 4, price_data_json: price,
      price_last_fetched_at: '2025-02-03T04:05:06Z',
    };
    await page.addInitScript(item => localStorage.setItem('ps2-music-wishlist', JSON.stringify([item])), item);
    const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
    const headers = { Authorization: `Bearer ${(await login.json()).token}` };
    let createdId: number | undefined;
    try {
      await page.goto('/');
      await page.locator('.boot-screen').press('Space');
      await page.getByRole('button', { name: mode === 'individual' ? 'Music' : 'Games', exact: true }).click();
      await page.locator('.admin-launch').click();
      await page.locator('#admin-password').fill('test-admin-password');
      await page.getByRole('button', { name: 'Log In' }).click();

      if (mode === 'individual') {
        await page.locator('.admin-panel .popup-close').click();
        await page.getByRole('button', { name: 'Show Music Wish List' }).click();
        await page.getByRole('button', { name: `Open ${item.title}` }).click();
      } else {
        await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
        await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
      }

      const createdResponse = page.waitForResponse(response =>
        response.url().endsWith('/api/wishlist/transfers/media') && response.request().method() === 'POST');
      await (mode === 'individual'
        ? page.getByRole('button', { name: 'Add to Library', exact: true })
        : page.locator('.bulk-add-button')).click();
      const response = await createdResponse;
      expect(response.ok()).toBeTruthy();
      createdId = (await response.json()).id;
      const stored = await page.request.get(`/api/media/${createdId}`);
      expect(stored.ok()).toBeTruthy();
      expect(await stored.json()).toMatchObject({
        title: item.title, platform: 'CD', genres: 'Rock, Pop', rating: 'E', players: 2,
        cooperative: 'Yes', publisher: 'Label', format: 'CD', region: 'US', tags: 'favorite',
        notes: 'notes', star_rating: 4, price_data_json: price,
        price_last_fetched_at: '2025-02-03T04:05:06Z',
      });
      await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || 'null').items.length)).toBe(0);
    } finally {
      if (createdId !== undefined) await page.request.delete(`/api/media/${createdId}`, { headers });
    }
  });
}

for (const kind of ['console', 'music'] as const) {
  test(`individual ${kind} transfer blocks duplicate submissions and shows failures`, async ({ page }) => {
    const item = kind === 'console'
      ? { wishlistId: 'one', wishlistKind: 'console', id: 'one', name: 'Test Console', shortName: 'ONE', logo: 'ONE' }
      : { wishlistId: 'one', wishlistKind: 'music', id: -1, title: 'Test Album', category: 'Music', genre: 'Rock' };
    const key = `ps2-${kind}-wishlist`;
    await page.addInitScript(({ key, item }) => localStorage.setItem(key, JSON.stringify([item])), { key, item });
    let attempts = 0;
    let release = () => {};
    const gate = new Promise<void>(resolve => { release = resolve; });
    await page.route(kind === 'console' ? '**/api/wishlist/transfers/console' : '**/api/wishlist/transfers/media', async route => {
      if (route.request().method() !== 'POST') {
        await route.continue();
        return;
      }
      attempts += 1;
      await gate;
      await route.fulfill({ status: 500, json: { detail: 'Transfer failed' } });
    });

    try {
      await page.goto('/');
      await page.locator('.boot-screen').press('Space');
      await page.getByRole('button', { name: kind === 'console' ? 'Games' : 'Music', exact: true }).click();
      await page.locator('.admin-launch').click();
      await page.locator('#admin-password').fill('test-admin-password');
      await page.getByRole('button', { name: 'Log In' }).click();
      await page.locator('.admin-panel .popup-close').click();
      await page.getByRole('button', { name: kind === 'console' ? 'Show Console Wish List' : 'Show Music Wish List' }).click();
      await page.getByRole('button', { name: kind === 'console' ? 'Select Test Console' : 'Open Test Album' }).click();
      const details = page.locator('.details-screen');
      const add = details.getByRole('button', { name: 'Add to Library' });
      await add.click();
      await expect.poll(() => attempts).toBe(1);
      await expect(add).toBeDisabled();
      await expect(details.getByRole('button', { name: 'Edit', exact: true })).toBeDisabled();
      await expect(details.getByRole('button', { name: 'Delete', exact: true })).toBeDisabled();
      release();
      await expect(details.getByRole('alert')).toHaveText(
        'Could not confirm the transfer. Check the library before retrying.',
      );
      await expect(add).toBeEnabled();
      expect(attempts).toBe(1);
    } finally {
      release();
    }
  });
}

test('individual transfer warns and prevents retry when removal cannot be saved', async ({ page }) => {
  const album = {
    wishlistId: 'one', wishlistKind: 'music', id: -1, title: 'Test Album',
    category: 'Music', genre: 'Rock',
  };
  await page.addInitScript(item => localStorage.setItem('ps2-music-wishlist', JSON.stringify([item])), album);
  let attempts = 0;
  await page.route('**/api/wishlist/transfers/media', async route => {
    if (route.request().method() !== 'POST') {
      await route.continue();
      return;
    }
    attempts += 1;
    await route.fulfill({ json: { id: 101 } });
  });
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Music', exact: true }).click();
  await page.locator('.admin-launch').click();
  await page.locator('#admin-password').fill('test-admin-password');
  await page.getByRole('button', { name: 'Log In' }).click();
  await page.locator('.admin-panel .popup-close').click();
  await page.getByRole('button', { name: 'Show Music Wish List' }).click();
  await page.getByRole('button', { name: 'Open Test Album' }).click();
  await page.evaluate(() => {
    const original = Storage.prototype.setItem;
    Storage.prototype.setItem = function(key, value) {
      if (key === 'ps2-music-wishlist-coordinated-v1') throw new DOMException('Storage full', 'QuotaExceededError');
      return original.call(this, key, value);
    };
  });
  const details = page.locator('.details-screen');
  const add = details.getByRole('button', { name: 'Add to Library' });
  await add.click();
  await expect(details.getByRole('alert')).toHaveText(
    'Added to the library, but the wish list could not be updated. Check the library before retrying.',
  );
  await expect(add).toBeDisabled();
  expect(attempts).toBe(1);
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || 'null').items.length)).toBe(1);
});

for (const failure of ['network', 'server'] as const) {
  test(`bulk transfer reports ${failure} results as unconfirmed`, async ({ page }) => {
    const items = ['Unconfirmed Album', 'Added Album'].map((title, index) => ({
      wishlistId: String(index), wishlistKind: 'music', id: -index - 1,
      title, category: 'Music', artist: 'Artist', genre: 'Rock',
    }));
    await page.addInitScript(items => localStorage.setItem('ps2-music-wishlist', JSON.stringify(items)), items);
    let attempts = 0;
    await page.route('**/api/wishlist/transfers/media', async route => {
      if (route.request().method() !== 'POST') {
        await route.continue();
        return;
      }
      attempts += 1;
      if (attempts === 1 && failure === 'network') {
        await route.abort();
      } else {
        await route.fulfill(attempts === 1
          ? { status: 500, json: { detail: 'Server error' } }
          : { json: { id: 101 } });
      }
    });

    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
    await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
    await page.locator('.bulk-add-button').click();
    const status = page.locator('.bulk-add-status');
    await expect(status).toContainText('Complete: 1 succeeded, 0 failed. 1 transfer result is unconfirmed; check the library before retrying.');
    await expect(status.locator('.bulk-result-item', { hasText: 'Unconfirmed Album' }))
      .toContainText(failure === 'server' ? 'Result unconfirmed (HTTP 500)' : 'Result unconfirmed');
    await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || 'null').items
      .map((item: { title: string }) => item.title))).toEqual(['Unconfirmed Album']);
    expect(attempts).toBe(2);
  });
}

test('bulk transfer shows a storage warning and retains entries when removal fails', async ({ page }) => {
  const album = {
    wishlistId: 'one', wishlistKind: 'music', id: -1, title: 'Test Album',
    category: 'Music', genre: 'Rock',
  };
  await page.addInitScript(item => localStorage.setItem('ps2-music-wishlist', JSON.stringify([item])), album);
  await page.route('**/api/wishlist/transfers/media', async route => {
    if (route.request().method() === 'POST') await route.fulfill({ json: { id: 101 } });
    else await route.continue();
  });
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await page.locator('.admin-launch').click();
  await page.locator('#admin-password').fill('test-admin-password');
  await page.getByRole('button', { name: 'Log In' }).click();
  await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
  await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
  await page.evaluate(() => {
    const original = Storage.prototype.setItem;
    Storage.prototype.setItem = function(key, value) {
      if (key === 'ps2-music-wishlist-coordinated-v1') throw new DOMException('Storage full', 'QuotaExceededError');
      return original.call(this, key, value);
    };
  });
  await page.locator('.bulk-add-button').click();
  await expect(page.locator('.bulk-add-status')).toContainText(
    '1 item was added, but the wish list could not be updated. Check the library before retrying.',
  );
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || 'null').items.length)).toBe(1);
});

test('session expiry warns that completed transfers remain on the wish list', async ({ page }) => {
  const items = ['First Album', 'Second Album'].map((title, index) => ({
    wishlistId: String(index),
    wishlistKind: 'music',
    id: -index - 1,
    title,
    category: 'Music',
    artist: 'Artist',
    genre: 'Rock',
  }));
  await page.addInitScript(items => localStorage.setItem('ps2-music-wishlist', JSON.stringify(items)), items);
  let attempts = 0;
  await page.route('**/api/wishlist/transfers/media', async route => {
    if (route.request().method() !== 'POST') {
      await route.continue();
      return;
    }
    attempts += 1;
    await route.fulfill(attempts === 1
      ? { json: { id: 101 } }
      : { status: 401, json: { detail: 'Session expired' } });
  });

  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await page.locator('.admin-launch').click();
  await page.locator('#admin-password').fill('test-admin-password');
  await page.getByRole('button', { name: 'Log In' }).click();
  await page.locator('.admin-hub-card', { hasText: 'Wish List Manager' }).click();
  await page.locator('.admin-subtabs').getByRole('button', { name: 'Music', exact: true }).click();
  await page.locator('.bulk-add-button').click();

  await expect(page.locator('.admin-login .admin-error')).toHaveText(
    'Session expired after 1 item was added. They remain on the wish list; review them before retrying.',
  );
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || 'null').items.length)).toBe(2);
  expect(attempts).toBe(2);
});
