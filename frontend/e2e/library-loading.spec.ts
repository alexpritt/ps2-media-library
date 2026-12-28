import { test, expect } from '@playwright/test';

for (const { category, failure, width } of [
  { category: 'Games', failure: 'http', width: 390 },
  { category: 'Music', failure: 'network', width: 1024 },
  { category: 'Music', failure: 'invalid JSON', width: 1024 },
] as const) {
  test(`${category} library reports ${failure} errors and can retry`, async ({ page }) => {
    let attempts = 0;
    await page.route(/\/api\/media\?/, async route => {
      attempts += 1;
      if (attempts === 1) {
        if (failure === 'http') {
          await route.fulfill({ status: 503, json: { detail: 'Unavailable' } });
        } else if (failure === 'network') {
          await route.abort();
        } else {
          await route.fulfill({ status: 200, body: 'not JSON' });
        }
        return;
      }

      const platform = new URL(route.request().url()).searchParams.get('platform');
      await route.fulfill({
        json: [{
          id: 98765,
          title: 'Retry Test Item',
          category,
          platform,
          genre: 'Action',
          genres: null,
          year_released: null,
          release_date: null,
          rating: null,
          players: null,
          cooperative: null,
          artist: null,
          publisher: null,
          format: null,
          region: null,
          cover_image: null,
          spine_image: null,
          disc_image: null,
          tags: null,
          notes: null,
          star_rating: null,
        }],
      });
    });

    await page.setViewportSize({ width, height: 844 });
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: category, exact: true }).click();
    if (category === 'Games') {
      await page.locator('.console-card').first().click();
    }

    await expect(page.getByRole('alert')).toHaveText('Could not load your library. Check your connection and try again.');
    await expect(page.locator('.library-screen .library-header-subcopy')).toHaveText('LIBRARY UNAVAILABLE');
    await expect(page.getByRole('button', { name: `${category === 'Games' ? 'CIB' : 'STANDARD'} TOTAL UNAVAILABLE` })).toBeVisible();
    await expect(page.getByText('No games found on memory card...')).toHaveCount(0);

    const retry = page.getByRole('button', { name: 'Retry', exact: true });
    await expect(retry).toBeInViewport();
    await retry.click();
    await expect(page.getByRole('button', { name: 'Open Retry Test Item' })).toBeVisible();
    await expect(page.locator('.library-screen .library-header-subcopy')).toContainText('1 ');
    await expect(page.getByRole('alert')).toHaveCount(0);
    expect(attempts).toBe(2);
  });
}

test('a successfully loaded empty game library remains an empty state', async ({ page }) => {
  await page.route(/\/api\/media\?/, route => route.fulfill({ json: [] }));
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await page.locator('.console-card').first().click();

  await expect(page.getByText('No games found on memory card...')).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0);
  await expect(page.locator('.library-screen .library-header-subcopy')).toContainText('0 GAMES');
});

for (const { category, width } of [
  { category: 'Games', width: 390 },
  { category: 'Music', width: 390 },
  { category: 'Music', width: 1280 },
] as const) {
  test(`${category} search explains empty results and restores the library at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.route(/\/api\/media\?/, route => route.fulfill({ json: [{
      id: 98765, title: 'Visible Sample', category,
      platform: 'PlayStation 2', artist: 'Sample Artist',
    }] }));
    await page.goto('/');
    await page.getByRole('button', { name: category, exact: true }).click();
    if (category === 'Games') {
      await page.getByRole('button', { name: 'Select PlayStation 2' }).click();
    }

    const card = page.getByRole('button', { name: 'Open Visible Sample' });
    await expect(card.locator('.library-title')).toHaveCSS('opacity', '1');
    const searchToggle = page.getByRole('button', { name: 'Toggle search' });
    await expect(searchToggle).toHaveAttribute('aria-expanded', 'false');
    if (width > 640) {
      await searchToggle.hover();
      await expect(page.locator('.library-search-shell')).toHaveCSS('width', '42px');
    }
    await searchToggle.click();
    await expect(searchToggle).toHaveAttribute('aria-expanded', 'true');
    const search = page.getByRole('searchbox', { name: 'Search library' });
    await expect(search).toBeInViewport({ ratio: 1 });
    await search.fill('no matching title');
    await expect(page.getByText('No titles match your search or filters.')).toBeVisible();
    await page.getByRole('button', { name: 'Clear search and filters' }).click();
    await expect(card).toBeVisible();
    await expect(page.getByRole('searchbox', { name: 'Search library' })).toHaveValue('');
  });
}

test('an empty music library has an explanatory state', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.route(/\/api\/media\?/, route => route.fulfill({ json: [] }));
  await page.goto('/');
  await page.getByRole('button', { name: 'Music', exact: true }).click();
  await expect(page.getByText('No albums in your library yet.')).toBeVisible();
});

for (const { width, height, category } of [
  { width: 390, height: 844, category: 'Games' },
  { width: 390, height: 600, category: 'Music' },
  { width: 320, height: 568, category: 'Games' },
  { width: 768, height: 800, category: 'Games' },
] as const) {
  test(`${category} controls and content have separate space at ${width}x${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.route('**/api/media**', route => route.fulfill({ json: Array.from({ length: 20 }, (_, index) => ({
      id: 70000 + index, title: `Layout item ${index}`, category,
      platform: 'PlayStation 2', artist: 'Sample Artist',
    })) }));
    await page.goto('/');
    await page.getByRole('button', { name: category, exact: true }).click();

    if (category === 'Games') {
      const consoleHud = await page.locator('.console-hud').boundingBox();
      const consoleGrid = await page.locator('.console-grid').boundingBox();
      expect(consoleHud).not.toBeNull();
      expect(consoleGrid).not.toBeNull();
      expect(consoleGrid!.y).toBeGreaterThanOrEqual(consoleHud!.y + consoleHud!.height);
      await page.getByRole('button', { name: 'Select PlayStation 2' }).click();
      const players = page.getByRole('button', { name: 'Filter by player count' });
      await page.getByRole('button', { name: 'Show Game Wish List' }).focus();
      await page.keyboard.press('Tab');
      await expect(players).toBeFocused();
      await expect(players).toHaveCSS('outline-style', 'solid');
    }

    const searchToggle = page.getByRole('button', { name: 'Toggle search' });
    if (width <= 640) {
      await expect(searchToggle).toHaveCSS('min-height', '52px');
      expect(await searchToggle.evaluate(element => getComputedStyle(element, '::after').opacity)).toBe('1');
      const total = page.locator('.library-toolbar .collection-total-icon');
      const totalLabel = await total.getAttribute('aria-label');
      expect(await total.getAttribute('data-hover-label')).toBe(totalLabel);
      expect([`"${totalLabel}"`, 'attr(data-hover-label)'])
        .toContain(await total.evaluate(element => getComputedStyle(element, '::after').content));
    }
    await searchToggle.click();
    const search = page.getByRole('searchbox', { name: 'Search library' });
    await expect(search).toBeInViewport({ ratio: 1 });
    await expect.poll(async () => {
      const currentGrid = await page.locator('.library-grid').boundingBox();
      const currentSearch = await search.boundingBox();
      return currentGrid && currentSearch ? currentGrid.y - (currentSearch.y + currentSearch.height) : -1;
    }).toBeGreaterThanOrEqual(0);
    const hud = await page.locator('.library-hud').boundingBox();
    const grid = await page.locator('.library-grid').boundingBox();
    const searchBox = await search.boundingBox();
    expect(hud).not.toBeNull();
    expect(grid).not.toBeNull();
    expect(searchBox).not.toBeNull();
    expect(grid!.y).toBeGreaterThanOrEqual(hud!.y + hud!.height);
    if (width <= 640) {
      expect(searchBox!.y + searchBox!.height).toBeLessThanOrEqual(grid!.y);
    }
    await search.fill('Layout item');
    await expect(page.getByRole('button', { name: 'Open Layout item 0' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Next page' })).toBeInViewport({ ratio: 1 });
    await page.getByRole('button', { name: 'Open Layout item 0' }).click();
    await expect(page.locator('.details-screen')).toBeVisible();
    await page.locator('.details-screen').getByRole('button', { name: 'Close details' }).click();
    await expect(page.locator('.details-screen')).toHaveCount(0);
  });
}

test('a stale library failure does not replace the wish list', async ({ page }) => {
  let releaseRequest = () => {};
  const requestGate = new Promise<void>(resolve => { releaseRequest = resolve; });
  let requestStarted = false;
  await page.route(/\/api\/media\?/, async route => {
    requestStarted = true;
    await requestGate;
    await route.abort();
  });

  try {
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.locator('.console-card').first().click();
    await expect.poll(() => requestStarted).toBe(true);
    await expect(page.getByRole('status')).toHaveText('Loading library...');
    await expect(page.locator('.library-screen .library-header-subcopy')).toHaveText('LOADING LIBRARY...');

    await page.getByRole('button', { name: 'Show Game Wish List' }).click();
    await expect(page.getByText('No games on this wish list yet...')).toBeVisible();
    const failedRequest = page.waitForEvent('requestfailed', {
      predicate: request => /\/api\/media\?/.test(request.url()),
    });
    releaseRequest();
    await failedRequest;
    await expect(page.getByRole('alert')).toHaveCount(0);
    await expect(page.locator('.library-screen .library-header-subcopy')).toContainText('WISH LIST');
  } finally {
    releaseRequest();
  }
});
