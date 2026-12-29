import { test, expect, type Page } from '@playwright/test';

async function trackCollectionCancellations(page: Page) {
  await page.addInitScript(() => {
    const fetchOriginal = window.fetch;
    const cancelled: string[] = [];
    (window as Window & { cancelledCollectionRequests: string[] }).cancelledCollectionRequests = cancelled;
    window.fetch = (input, init) => {
      const url = new URL(typeof input === 'string' ? input : input instanceof URL ? input.href : input.url, location.href);
      if (url.pathname === '/api/media' && init?.signal) {
        init.signal.addEventListener('abort', () => cancelled.push(url.search), { once: true });
      }
      return fetchOriginal(input, init);
    };
  });
}

const pagedAlbums = Array.from({ length: 101 }, (_, index) => ({
  id: index + 1,
  title: `Paged Album ${index + 1}`,
  category: 'Music',
  genre: 'Rock',
  platform: null,
  genres: null,
  year_released: null,
  release_date: null,
  rating: null,
  players: null,
  cooperative: null,
  artist: 'Sample Artist',
  publisher: null,
  format: null,
  region: null,
  cover_image: null,
  spine_image: null,
  disc_image: null,
  tags: null,
  notes: null,
  star_rating: null,
}));

test('all metadata pages are available to library search', async ({ page }) => {
  const requests: string[] = [];
  await page.route('**/api/media**', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname !== '/api/media') return route.continue();
    expect(request.headers().prefer).toBe('collection=paged, artwork=references');
    const after = url.searchParams.get('after_id');
    if (url.searchParams.get('category') === 'Music') requests.push(after ?? 'first');
    if (after) expect(url.searchParams.get('through_id')).toBe('101');
    await route.fulfill({
      json: after
        ? { items: pagedAlbums.slice(100), nextAfter: null, throughId: 101 }
        : { items: pagedAlbums.slice(0, 100), nextAfter: 100, throughId: 101 },
    });
  });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/');
  await page.getByRole('button', { name: 'Music', exact: true }).click();
  await expect(page.locator('.library-screen .library-header-subcopy')).toContainText('101 ');
  expect(requests).toEqual(['first', '100']);
  await page.getByRole('button', { name: 'Toggle search' }).click();
  await page.getByRole('searchbox', { name: 'Search library' }).fill('Paged Album 101');
  await expect(page.getByRole('button', { name: 'Open Paged Album 101' })).toBeVisible();
});

test('search and filters reuse the sorted collection while preserving matching and local ratings', async ({ page }) => {
  await page.addInitScript(() => {
    const original = String.prototype.localeCompare;
    const tracked = window as Window & { libraryTitleComparisons: number };
    tracked.libraryTitleComparisons = 0;
    String.prototype.localeCompare = function (other, locales, options) {
      if (String(this).startsWith('Benchmark Title') && other.startsWith('Benchmark Title')) {
        tracked.libraryTitleComparisons += 1;
      }
      return original.call(this, other, locales, options);
    };
    localStorage.setItem('ps2-local-star-rating-overrides', JSON.stringify({ 1: 5 }));
  });
  const items = pagedAlbums.slice(0, 50).map((item, index) => ({
    ...item,
    title: `Benchmark Title ${String(50 - index).padStart(3, '0')}`,
    category: 'Games',
    platform: 'PlayStation 2',
    players: index === 0 ? 2 : 1,
    notes: index === 0 ? 'A secret needle in the notes' : null,
    star_rating: index === 1 ? 5 : null,
  }));
  await page.route(/\/api\/media\?/, route => route.fulfill({ json: items }));
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await page.getByRole('button', { name: 'Select PlayStation 2' }).click();
  await expect(page.locator('.library-card .library-title').first()).toHaveText('Benchmark Title 001');
  expect(await page.evaluate(() => (window as Window & { libraryTitleComparisons: number }).libraryTitleComparisons)).toBeGreaterThan(0);
  await page.evaluate(() => { (window as Window & { libraryTitleComparisons: number }).libraryTitleComparisons = 0; });

  await page.getByRole('button', { name: 'Toggle search' }).click();
  const search = page.getByRole('searchbox', { name: 'Search library' });
  await search.fill('  SECRET NEEDLE  ');
  await expect(page.getByRole('button', { name: 'Open Benchmark Title 050' })).toBeVisible();
  await expect(page.locator('.library-card')).toHaveCount(1);
  await search.fill('player count 2');
  await expect(page.getByRole('button', { name: 'Open Benchmark Title 050' })).toBeVisible();
  await page.getByRole('button', { name: 'Filter by star rating' }).click();
  await page.getByRole('menuitem', { name: '5★+' }).click();
  await expect(page.locator('.library-card')).toHaveCount(1);
  await expect(page.getByRole('button', { name: 'Open Benchmark Title 050' })).toBeVisible();
  expect(await page.evaluate(() => (window as Window & { libraryTitleComparisons: number }).libraryTitleComparisons)).toBe(0);

  items.push({ ...items[0], id: 51, title: 'Benchmark Title 000', notes: null });
  await page.getByRole('button', { name: 'Back', exact: true }).click();
  await page.getByRole('button', { name: 'Select PlayStation 2' }).click();
  await expect(page.locator('.library-card .library-title').first()).toHaveText('Benchmark Title 000');
  expect(await page.evaluate(() => (window as Window & { libraryTitleComparisons: number }).libraryTitleComparisons)).toBeGreaterThan(0);
});

test('a malformed later page fails the whole library and retry reloads it', async ({ page }) => {
  let failNextPage = true;
  await page.route('**/api/media**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname !== '/api/media') return route.continue();
    const after = url.searchParams.get('after_id');
    const invalid = after && url.searchParams.get('category') === 'Music' && failNextPage;
    if (invalid) failNextPage = false;
    await route.fulfill({
      json: after
        ? { items: pagedAlbums.slice(100), nextAfter: null, throughId: invalid ? 102 : 101 }
        : { items: pagedAlbums.slice(0, 100), nextAfter: 100, throughId: 101 },
    });
  });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/');
  await page.getByRole('button', { name: 'Music', exact: true }).click();
  await expect(page.getByRole('alert')).toHaveText('Could not load your library. Check your connection and try again.');
  await expect(page.getByRole('button', { name: 'Open Paged Album 1', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'Retry', exact: true }).click();
  await expect(page.locator('.library-screen .library-header-subcopy')).toContainText('101 ');
  await expect(page.getByRole('alert')).toHaveCount(0);
});

test('a stale later page cannot replace the wish list', async ({ page }) => {
  let releasePage = () => {};
  const gate = new Promise<void>(resolve => { releasePage = resolve; });
  let pageStarted = false;
  let pageFinished = false;
  await trackCollectionCancellations(page);
  await page.route('**/api/media**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname !== '/api/media') return route.continue();
    const after = url.searchParams.get('after_id');
    if (after && url.searchParams.get('category') === 'Music') {
      pageStarted = true;
      await gate;
    }
    await route.fulfill({
      json: after
        ? { items: pagedAlbums.slice(100), nextAfter: null, throughId: 101 }
        : { items: pagedAlbums.slice(0, 100), nextAfter: 100, throughId: 101 },
    }).catch(() => {});
    if (after && url.searchParams.get('category') === 'Music') pageFinished = true;
  });
  try {
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.goto('/');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await expect.poll(() => pageStarted).toBe(true);
    await page.getByRole('button', { name: 'Show Music Wish List' }).click();
    await expect.poll(() => page.evaluate(() =>
      (window as Window & { cancelledCollectionRequests: string[] }).cancelledCollectionRequests
        .some(query => new URLSearchParams(query).get('after_id') === '100'))).toBe(true);
    await expect(page.getByText('No albums on this wish list yet.')).toBeVisible();
    releasePage();
    await expect.poll(() => pageFinished).toBe(true);
    await expect(page.locator('.library-screen .library-header-subcopy')).toContainText('WISH LIST');
    await expect(page.getByRole('button', { name: 'Open Paged Album 1', exact: true })).toHaveCount(0);
  } finally {
    releasePage();
  }
});

for (const navigation of ['button', 'browser'] as const) {
  test(`leaving a loading library via ${navigation} cancels its request and history reloads it`, async ({ page }) => {
    let release = () => {};
    const gate = new Promise<void>(resolve => { release = resolve; });
    let requests = 0;
    await trackCollectionCancellations(page);
    await page.route('**/api/media**', async route => {
      const url = new URL(route.request().url());
      if (url.pathname !== '/api/media' || url.searchParams.get('category') !== 'Music') return route.continue();
      requests += 1;
      if (requests === 1) await gate;
      await route.fulfill({ json: [pagedAlbums[0]] }).catch(() => {});
    });
    try {
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await page.goto('/');
      await page.getByRole('button', { name: 'Music', exact: true }).click();
      await expect.poll(() => requests).toBe(1);
      await expect(page.locator('.library-screen')).toBeVisible();
      if (navigation === 'button') await page.getByRole('button', { name: 'Back', exact: true }).click();
      else await page.goBack();
      await expect.poll(() => page.evaluate(() =>
        (window as Window & { cancelledCollectionRequests: string[] }).cancelledCollectionRequests
          .some(query => new URLSearchParams(query).get('category') === 'Music'))).toBe(true);
      await expect(page.getByRole('button', { name: 'Games', exact: true })).toBeVisible();
      release();
      if (navigation === 'button') await page.goBack();
      else await page.goForward();
      await expect(page.getByRole('button', { name: 'Open Paged Album 1', exact: true })).toBeVisible();
      expect(requests).toBe(2);
      await expect(page.getByRole('alert')).toHaveCount(0);
    } finally {
      release();
    }
  });
}

test('opening a shared item cancels an unrelated in-flight library request', async ({ page }) => {
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  let requests = 0;
  const token = 'a'.repeat(32);
  await trackCollectionCancellations(page);
  await page.route(`**/api/shared-media/${token}`, route => route.fulfill({ json: pagedAlbums[0] }));
  await page.route('**/api/media**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname !== '/api/media' || url.searchParams.get('category') !== 'Music') return route.continue();
    requests += 1;
    if (requests === 1) await gate;
    await route.fulfill({ json: [pagedAlbums[0]] }).catch(() => {});
  });
  try {
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.goto('/');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await expect.poll(() => requests).toBe(1);
    await expect(page.locator('.library-screen')).toBeVisible();
    await page.evaluate(token => {
      const state = { stage: 'details', category: 'Music', console: null, itemId: 1, page: 0 };
      history.pushState(state, '', `/?item=${token}`);
      dispatchEvent(new PopStateEvent('popstate', { state }));
    }, token);
    await expect.poll(() => page.evaluate(() =>
      (window as Window & { cancelledCollectionRequests: string[] }).cancelledCollectionRequests
        .some(query => new URLSearchParams(query).get('category') === 'Music'))).toBe(true);
    await expect(page.locator('.details-line-2')).toHaveText('Paged Album 1');
    await expect.poll(() => requests).toBe(2);
    release();
    await expect(page.locator('.details-line-2')).toHaveText('Paged Album 1');
  } finally {
    release();
  }
});

test('real collection pages include every matching album', async ({ page }) => {
  test.setTimeout(60_000);
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const ids: number[] = [];
  const pageCursors: string[] = [];
  try {
    for (let index = 1; index <= 101; index++) {
      const response = await page.request.post('/api/media', { headers, data: {
        title: `Real Paged Album ${index}`, category: 'Music', genre: 'Rock', price_data_json: '{}',
      } });
      expect(response.ok()).toBeTruthy();
      ids.push((await response.json()).id);
    }
    page.on('response', response => {
      const url = new URL(response.url());
      if (url.pathname === '/api/media' && url.searchParams.get('category') === 'Music') {
        pageCursors.push(url.searchParams.get('after_id') ?? 'first');
      }
    });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.goto('/');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Toggle search' })).toBeVisible();
    await expect.poll(() => pageCursors.length).toBeGreaterThan(1);
    await page.getByRole('button', { name: 'Toggle search' }).click();
    await page.getByRole('searchbox', { name: 'Search library' }).fill('Real Paged Album 101');
    await expect(page.getByRole('button', { name: 'Open Real Paged Album 101' })).toBeVisible();
    expect(pageCursors[0]).toBe('first');
  } finally {
    for (const id of ids) {
      const response = await page.request.delete(`/api/media/${id}`, { headers });
      expect(response.ok()).toBeTruthy();
    }
  }
});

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
  await trackCollectionCancellations(page);
  await page.route(/\/api\/media\?/, async route => {
    requestStarted = true;
    await requestGate;
    await route.abort().catch(() => {});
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
    await expect.poll(() => page.evaluate(() =>
      (window as Window & { cancelledCollectionRequests: string[] }).cancelledCollectionRequests
        .some(query => new URLSearchParams(query).get('category') === 'Games'))).toBe(true);
    await expect(page.getByText('No games on this wish list yet...')).toBeVisible();
    releaseRequest();
    await expect(page.getByRole('alert')).toHaveCount(0);
    await expect(page.locator('.library-screen .library-header-subcopy')).toContainText('WISH LIST');
  } finally {
    releaseRequest();
  }
});
