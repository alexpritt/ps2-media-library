import { test, expect } from '@playwright/test';

for (const kind of ['Games', 'Music'] as const) {
  test(`${kind} item links survive history and reload`, async ({ page }) => {
    const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
    const headers = { Authorization: `Bearer ${(await login.json()).token}` };
    const title = `Shared ${kind} Item`;
    const created = await page.request.post('/api/media', { headers, data: {
      title, category: kind, genre: 'Action',
      platform: kind === 'Games' ? 'PlayStation 2' : null,
      price_data_json: '{}',
    } });
    expect(created.ok()).toBeTruthy();
    const id = (await created.json()).id;
    try {
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await page.addInitScript(() => {
        Object.defineProperty(navigator, 'clipboard', { configurable: true, value: {
          writeText: async (value: string) => {
            (window as Window & { copiedItemLink?: string }).copiedItemLink = value;
          },
        } });
      });
      await page.goto('/?campaign=kept');
      await page.getByRole('button', { name: kind, exact: true }).click();
      if (kind === 'Games') await page.getByRole('button', { name: 'Select PlayStation 2' }).click();
      await page.getByRole('button', { name: `Open ${title}` }).click();
      await expect(page.locator('.details-line-2')).toHaveText(title);
      await page.getByRole('button', { name: 'Copy link' }).click();
      await expect(page.getByRole('status')).toHaveText('Link copied.');
      const copied = await page.evaluate(() => (window as Window & { copiedItemLink?: string }).copiedItemLink);
      const token = new URL(page.url()).searchParams.get('item');
      expect(token).toMatch(/^[a-f0-9]{32}$/);
      expect(new URL(page.url()).searchParams.get('campaign')).toBe('kept');
      expect(copied).toBe(`${new URL(page.url()).origin}/?item=${token}`);

      await page.goBack();
      await expect(page.locator('.library-screen')).toBeVisible();
      expect(new URL(page.url()).searchParams.has('item')).toBe(false);
      await page.goForward();
      await expect(page.locator('.details-line-2')).toHaveText(title);
      await page.reload();
      await expect(page.locator('.details-line-2')).toHaveText(title);
      await page.locator('.details-screen').getByRole('button', { name: 'Close details' }).click();
      await expect(page.locator('.details-screen')).toHaveCount(0);
      await expect(page.getByRole('button', { name: `Open ${title}` })).toBeVisible();
      expect(new URL(page.url()).searchParams.has('item')).toBe(false);
    } finally {
      await page.request.delete(`/api/media/${id}`, { headers });
    }
  });
}

test('invalid and deleted item links explain the problem and allow returning to the menu', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/?campaign=kept&item=bad');
  await expect(page.getByRole('alert')).toHaveText('This item link is invalid.');
  await expect(page.getByRole('button', { name: 'Retry' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Go to menu' }).click();
  await expect(page.getByRole('button', { name: 'Games', exact: true })).toBeVisible();
  expect(new URL(page.url()).searchParams.get('campaign')).toBe('kept');
  expect(new URL(page.url()).searchParams.has('item')).toBe(false);

  await page.goto(`/?item=${'f'.repeat(32)}`);
  await expect(page.getByRole('alert')).toHaveText('This item is no longer available.');
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(page.getByRole('alert')).toHaveText('This item is no longer available.');
  await page.getByRole('button', { name: 'Go to menu' }).click();
  await expect(page.getByRole('button', { name: 'Music', exact: true })).toBeVisible();
});

test('an unavailable shared item can be retried', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const created = await page.request.post('/api/media', { headers, data: {
    title: 'Retry Shared Album', category: 'Music', genre: 'Rock', price_data_json: '{}',
  } });
  const id = (await created.json()).id;
  const token = (await (await page.request.post(`/api/media/${id}/share-link`)).json()).token;
  let attempts = 0;
  try {
    await page.route(`**/api/shared-media/${token}`, async route => {
      attempts += 1;
      if (attempts === 1) await route.fulfill({ status: 503 });
      else await route.continue();
    });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.goto(`/?item=${token}`);
    await expect(page.getByRole('alert')).toHaveText('Could not load this item (503).');
    await page.getByRole('button', { name: 'Retry' }).click();
    await expect(page.locator('.details-line-2')).toHaveText('Retry Shared Album');
    expect(attempts).toBe(2);
  } finally {
    await page.request.delete(`/api/media/${id}`, { headers });
  }
});

test('navigation away cancels an in-flight shared item', async ({ page }) => {
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  let started = false;
  const token = 'a'.repeat(32);
  await page.route(`**/api/shared-media/${token}`, async route => {
    started = true;
    await gate;
    await route.fulfill({ status: 404 }).catch(() => {});
  });
  try {
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.goto('/');
    await page.goto(`/?item=${token}`, { waitUntil: 'domcontentloaded' });
    await expect.poll(() => started).toBe(true);
    await expect(page.getByRole('status')).toHaveText('Loading shared item...');
    await page.goBack({ waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('button', { name: 'Games', exact: true })).toBeVisible();
    release();
    await expect(page.getByRole('alert')).toHaveCount(0);
    await expect(page.locator('.details-screen')).toHaveCount(0);
  } finally {
    release();
  }
});

test('clipboard failure leaves a usable address and link creation errors are visible', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const created = await page.request.post('/api/media', { headers, data: {
    title: 'Copy Failure Album', category: 'Music', genre: 'Rock', price_data_json: '{}',
  } });
  const id = (await created.json()).id;
  try {
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.addInitScript(() => Object.defineProperty(navigator, 'clipboard', {
      configurable: true, value: { writeText: async () => { throw new Error('Clipboard unavailable'); } },
    }));
    await page.goto('/?campaign=kept');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.getByRole('button', { name: 'Open Copy Failure Album' }).click();
    await page.route(`**/api/media/${id}/share-link`, route => route.fulfill({ status: 503 }));
    await page.getByRole('button', { name: 'Copy link' }).click();
    await expect(page.getByRole('status')).toHaveText('Could not create link. Try again.');
    expect(new URL(page.url()).searchParams.has('item')).toBe(false);
    await page.unroute(`**/api/media/${id}/share-link`);
    await page.getByRole('button', { name: 'Copy link' }).click();
    await expect(page.getByRole('status')).toHaveText('Could not copy. Use the address in your browser.');
    expect(new URL(page.url()).searchParams.get('item')).toMatch(/^[a-f0-9]{32}$/);
    await page.reload();
    await expect(page.locator('.details-line-2')).toHaveText('Copy Failure Album');
  } finally {
    await page.request.delete(`/api/media/${id}`, { headers });
  }
});

test('a late share response cannot change a different screen', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const created = await page.request.post('/api/media', { headers, data: {
    title: 'Late Share Album', category: 'Music', genre: 'Rock', price_data_json: '{}',
  } });
  const id = (await created.json()).id;
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  let started = false;
  try {
    await page.route(`**/api/media/${id}/share-link`, async route => {
      started = true;
      await gate;
      await route.continue().catch(() => {});
    });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.goto('/');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.getByRole('button', { name: 'Open Late Share Album' }).click();
    await page.getByRole('button', { name: 'Copy link' }).click();
    await expect.poll(() => started).toBe(true);
    await page.locator('.details-screen').getByRole('button', { name: 'Close details' }).click();
    await expect(page.locator('.library-screen')).toBeVisible();
    const response = page.waitForResponse(`**/api/media/${id}/share-link`);
    release();
    expect((await response).ok()).toBeTruthy();
    await expect(page.locator('.details-screen')).toHaveCount(0);
    await expect.poll(() => new URL(page.url()).searchParams.has('item')).toBe(false);
  } finally {
    release();
    await page.request.delete(`/api/media/${id}`, { headers });
  }
});

test('wish list details do not offer owned-item links', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('ps2-music-wishlist', JSON.stringify([{
    id: -1, wishlistId: 'private-test-entry', wishlistKind: 'music',
    title: 'Wish List Album', category: 'Music', genre: 'Rock',
  }])));
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/');
  await page.getByRole('button', { name: 'Music', exact: true }).click();
  await page.getByRole('button', { name: 'Show Music Wish List' }).click();
  await page.getByRole('button', { name: 'Open Wish List Album' }).click();
  await expect(page.locator('.details-line-2')).toHaveText('Wish List Album');
  await expect(page.getByRole('button', { name: 'Copy link' })).toHaveCount(0);
  expect(new URL(page.url()).searchParams.has('item')).toBe(false);
});
