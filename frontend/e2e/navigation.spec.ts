import { test, expect } from '@playwright/test';

/**
 * Covers the core navigation journey: boot intro skip -> console select ->
 * library grid with working search. This is the minimal smoke path every
 * other flow depends on.
 */
test('boot skip leads to console select and library search', async ({ page }) => {
  await page.goto('/');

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

test('boot keyboard controls work while collection data is loading', async ({ page }) => {
  let releaseSystems = () => {};
  const systemsGate = new Promise<void>(resolve => { releaseSystems = resolve; });
  let systemsRequested = false;
  await page.route('**/api/systems', async route => {
    systemsRequested = true;
    await systemsGate;
    await route.continue();
  });
  await page.route('**/ps2-intro*', () => {});
  await page.addInitScript(() => {
    HTMLMediaElement.prototype.play = async () => {};
  });

  try {
    const mediaResponse = page.waitForResponse('**/api/media');
    await page.goto('/', { waitUntil: 'domcontentloaded' });
    await expect.poll(() => systemsRequested).toBe(true);
    await mediaResponse;
    const boot = page.locator('.boot-screen');
    const video = page.locator('.boot-video');
    await expect(video).toHaveJSProperty('muted', true);

    await page.keyboard.press('m');
    await expect(video).toHaveJSProperty('muted', false);
    await video.dispatchEvent('loadedmetadata');
    await expect(video).toHaveJSProperty('muted', false);

    await boot.focus();
    await page.keyboard.press('m');
    await expect(video).toHaveJSProperty('muted', true);

    await page.keyboard.press('Space');
    const games = page.getByRole('button', { name: 'Games', exact: true });
    await expect(games).toBeVisible();
    await games.focus();
    await page.keyboard.press('Space');
    await expect(page.locator('.console-screen')).toBeVisible();

    releaseSystems();
    await expect.poll(() => page.evaluate(() => history.state.stage)).toBe('console');
  } finally {
    releaseSystems();
  }
});

test('boot remains usable when the backend is unavailable', async ({ page }) => {
  await page.route('**/api/**', route => route.abort());
  await page.route('**/ps2-intro*', () => {});
  const mediaFailure = page.waitForEvent('requestfailed', {
    predicate: request => request.url().endsWith('/api/media'),
  });

  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await mediaFailure;
  await page.keyboard.press('Space');
  await expect(page.getByRole('button', { name: 'Games', exact: true })).toBeVisible();
});

test('game search and player filters work together', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const ids: number[] = [];
  try {
    for (const [title, players] of [['Filter Solo', 1], ['Filter Co-op', 2]] as const) {
      const response = await page.request.post('/api/media', { headers, data: {
        title, category: 'Games', platform: 'PlayStation 2', genre: 'Action',
        players, price_data_json: '{}',
      } });
      expect(response.ok()).toBeTruthy();
      ids.push((await response.json()).id);
    }
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.getByRole('button', { name: 'Select PlayStation 2' }).click();
    const solo = page.getByRole('button', { name: 'Open Filter Solo' });
    const coop = page.getByRole('button', { name: 'Open Filter Co-op' });
    await expect(solo).toBeVisible();
    await expect(coop).toBeVisible();
    await page.getByRole('button', { name: 'Filter by player count' }).click();
    await page.getByRole('menuitem', { name: '2+ players' }).click();
    await expect(solo).toHaveCount(0);
    await expect(coop).toBeVisible();
    await page.getByRole('button', { name: 'Toggle search' }).click();
    await page.getByPlaceholder('Search title, genre, year...').fill('solo');
    await expect(coop).toHaveCount(0);
    await page.getByPlaceholder('Search title, genre, year...').fill('co-op');
    await expect(coop).toBeVisible();
    await page.getByRole('button', { name: 'Filter by player count' }).click();
    await page.getByRole('menuitem', { name: 'All', exact: true }).click();
    await page.getByPlaceholder('Search title, genre, year...').fill('solo');
    await expect(solo).toBeVisible();
  } finally {
    for (const id of ids) await page.request.delete(`/api/media/${id}`, { headers });
  }
});

for (const category of ['Games', 'Music'] as const) {
  test(`${category} library header stays readable at desktop widths`, async ({ page }) => {
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: category, exact: true }).click();
    if (category === 'Games') {
      await page.locator('.console-card').first().click();
    }

    const header = page.locator('.library-hud');
    const logo = header.locator('.site-brand-logo--header');
    const context = header.locator('.wishlist-context-copy');
    const toolbar = header.locator('.library-toolbar');
    const right = header.locator('.library-hud-right');
    const grid = page.locator('.library-grid');
    const search = page.getByPlaceholder('Search title, genre, year...');
    await expect(toolbar).toBeVisible();

    for (const searchOpen of [false, true]) {
      if (searchOpen) {
        await toolbar.getByRole('button', { name: 'Toggle search' }).click();
      }

      for (const { width, height } of [
        { width: 981, height: 768 },
        { width: 1024, height: 600 },
        { width: 1024, height: 768 },
        { width: 1250, height: 768 },
        { width: 1251, height: 768 },
        { width: 1440, height: 768 },
      ]) {
        await page.setViewportSize({ width, height });
        await expect.poll(async () => {
          const [logoBox, contextBox, toolbarBox, rightBox, gridBox] = await Promise.all([
            logo.boundingBox(),
            context.boundingBox(),
            toolbar.boundingBox(),
            right.boundingBox(),
            grid.boundingBox(),
          ]);
          if (!logoBox || !contextBox || !toolbarBox || !gridBox) return false;
          const overlaps = (a: typeof logoBox, b: typeof logoBox) =>
            a.x < b.x + b.width - 1 && a.x + a.width > b.x + 1
            && a.y < b.y + b.height - 1 && a.y + a.height > b.y + 1;
          return logoBox.width >= 120
            && !overlaps(logoBox, contextBox)
            && !overlaps(logoBox, toolbarBox)
            && !overlaps(contextBox, toolbarBox)
            && (!rightBox || (!overlaps(toolbarBox, rightBox)
              && !overlaps(logoBox, rightBox)
              && !overlaps(contextBox, rightBox)))
            && (!searchOpen || ((await search.boundingBox())?.width ?? 0) >= 140)
            && toolbarBox.y + toolbarBox.height <= gridBox.y;
        }, { message: `${category}, ${width}x${height}, search ${searchOpen ? 'open' : 'closed'}` }).toBe(true);
      }
    }
  });
}
