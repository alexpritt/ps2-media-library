import { test, expect } from '@playwright/test';

const overview = {
  totalGames: 2, cibTotal: 45,
  platformCounts: [{ platform: 'PlayStation 2', count: 2 }],
};

for (const { failure, width } of [
  { failure: 'http', width: 390 },
  { failure: 'network', width: 1024 },
  { failure: 'invalid JSON', width: 1440 },
  { failure: 'invalid shape', width: 1024 },
] as const) {
  test(`console overview reports ${failure} errors and retries at ${width}px`, async ({ page }) => {
    let attempts = 0;
    let releaseFirst = () => {};
    const firstGate = new Promise<void>(resolve => { releaseFirst = resolve; });
    await page.route(/\/api\/collection\/overview$/, async route => {
      attempts += 1;
      if (attempts === 1) {
        await firstGate;
        if (failure === 'http') {
          await route.fulfill({ status: 503 });
        } else if (failure === 'network') {
          await route.abort();
        } else if (failure === 'invalid JSON') {
          await route.fulfill({ body: 'not JSON' });
        } else {
          await route.fulfill({ json: { totalGames: 2, cibTotal: 45, platformCounts: [] } });
        }
      } else {
        await route.fulfill({ json: overview });
      }
    });

    try {
      await page.setViewportSize({ width, height: 844 });
      await page.goto('/', { waitUntil: 'domcontentloaded' });
      await page.locator('.boot-screen').press('Space');
      await page.getByRole('button', { name: 'Games', exact: true }).click();
      await page.mouse.move(0, 0);
      await expect.poll(() => attempts).toBe(1);
      const idleCount = width <= 980
        ? page.locator('.console-header-state--idle .console-header-count-copy')
        : page.locator('.console-header-inline-count');
      await expect(idleCount).toHaveText('LOADING COLLECTION...');
      await expect(page.getByRole('button', { name: 'EST. VALUE LOADING' })).toBeVisible();

      releaseFirst();
      const retry = page.getByRole('button', { name: 'Retry collection overview' });
      await expect(retry).toBeInViewport();
      await expect(idleCount).toHaveText('COLLECTION UNAVAILABLE');
      await expect(page.getByRole('button', { name: 'EST. VALUE UNAVAILABLE' })).toBeVisible();
      await expect.poll(async () => {
        const [logo, toolbar, count, grid] = await Promise.all([
          page.locator('.console-hud .site-brand-logo').boundingBox(),
          page.locator('.console-toolbar').boundingBox(),
          idleCount.boundingBox(),
          page.locator('.console-grid').boundingBox(),
        ]);
        if (!logo || !toolbar || !count || !grid) return false;
        const overlaps = (a: typeof logo, b: typeof logo) =>
          a.x < b.x + b.width - 1 && a.x + a.width > b.x + 1
          && a.y < b.y + b.height - 1 && a.y + a.height > b.y + 1;
        return !overlaps(logo, toolbar) && !overlaps(logo, count) && !overlaps(toolbar, count)
          && toolbar.x >= 0 && toolbar.x + toolbar.width <= width
          && count.x >= 0 && count.x + count.width <= width
          && toolbar.y + toolbar.height <= grid.y;
      }, { message: `console error header must fit at ${width}px` }).toBe(true);
      await page.locator('.console-card').first().hover();
      await expect(page.locator('.console-header-state--hover .console-header-count-copy')).toHaveText('COLLECTION UNAVAILABLE');

      await page.getByRole('button', { name: 'Show Console Wish List' }).click();
      await expect(idleCount).toHaveText('0 CONSOLES ON WISH LIST');
      await expect(page.getByRole('button', { name: 'EST. VALUE UNAVAILABLE' })).toBeVisible();
      await expect(retry).toHaveCount(0);
      await page.getByRole('button', { name: 'Show Console Library' }).click();
      await retry.click();
      await expect(idleCount).toHaveText('2 GAMES IN LIBRARY');
      await expect(page.getByRole('button', { name: 'EST. VALUE $45.00' })).toBeVisible();
      await expect(retry).toHaveCount(0);
      expect(attempts).toBe(2);
    } finally {
      releaseFirst();
    }
  });
}

test('public startup loads the overview but not collection metadata until a library opens', async ({ page }) => {
  const collectionRequests: string[] = [];
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/media' || url.pathname === '/api/collection/index') collectionRequests.push(url.search);
    await route.continue();
  });
  const response = page.waitForResponse('**/api/collection/overview');
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/');
  const overviewResponse = await response;
  expect(overviewResponse.ok()).toBe(true);
  const { totalGames } = await overviewResponse.json();
  expect(collectionRequests).toEqual([]);
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await page.mouse.move(0, 0);
  await expect(page.locator('.console-header-state--idle .console-header-count-copy'))
    .toHaveText(`${totalGames} ${totalGames === 1 ? 'GAME' : 'GAMES'} IN LIBRARY`);
  expect(collectionRequests).toEqual([]);
  await page.getByRole('button', { name: 'Back', exact: true }).click();
  await page.getByRole('button', { name: 'Music', exact: true }).click();
  await expect(page.getByText('No albums in your library yet.')).toBeVisible();
  expect(collectionRequests.some(query => new URLSearchParams(query).get('category') === 'Music')).toBe(true);
});

test('admin tools stay unavailable when full collection data fails and recover on retry', async ({ page }) => {
  let attempts = 0;
  await page.route(/\/api\/media$/, route => {
    attempts += 1;
    return attempts === 1 ? route.fulfill({ status: 503 }) : route.fulfill({ json: [] });
  });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await page.locator('.admin-launch').click();
  await page.locator('#admin-password').fill('test-admin-password');
  await page.getByRole('button', { name: 'Log In' }).click();
  await expect(page.getByRole('alert').filter({ hasText: 'Could not load collection management data' })).toBeVisible();
  const manager = page.locator('.admin-hub-card', { hasText: 'Library Manager' });
  await expect(manager).toBeDisabled();
  await page.getByRole('button', { name: 'Close admin panel', exact: true }).click();
  await page.getByRole('button', { name: 'Manage Systems', exact: true }).click();
  await expect(page.getByRole('alert').filter({ hasText: 'Could not load collection management data' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'System Manager', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'Retry collection data' }).click();
  await expect(page.getByRole('heading', { name: 'System Manager', exact: true })).toBeVisible();
  expect(attempts).toBe(2);
});

test('a stale overview failure does not replace a newer successful refresh', async ({ page }) => {
  let attempts = 0;
  let releaseFirst = () => {};
  const firstGate = new Promise<void>(resolve => { releaseFirst = resolve; });
  await page.addInitScript(() => {
    const fetchOriginal = window.fetch;
    (window as Window & { overviewCancelled: boolean }).overviewCancelled = false;
    window.fetch = (input, init) => {
      const url = new URL(typeof input === 'string' ? input : input instanceof URL ? input.href : input.url, location.href);
      if (url.pathname === '/api/collection/overview' && init?.signal) {
        init.signal.addEventListener('abort', () => {
          (window as Window & { overviewCancelled: boolean }).overviewCancelled = true;
        }, { once: true });
      }
      return fetchOriginal(input, init);
    };
  });
  await page.route(/\/api\/collection\/overview$/, async route => {
    attempts += 1;
    if (attempts === 1) {
      await firstGate;
      await route.abort().catch(() => {});
    } else {
      await route.fulfill({ json: overview });
    }
  });

  try {
    await page.goto('/', { waitUntil: 'domcontentloaded' });
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await expect.poll(() => attempts).toBe(1);
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    const failedRequest = page.waitForEvent('requestfailed', {
      predicate: request => /\/api\/collection\/overview$/.test(request.url()),
    });
    await page.getByRole('button', { name: 'Log In' }).click();
    await expect.poll(() => page.evaluate(() => (window as Window & { overviewCancelled: boolean }).overviewCancelled)).toBe(true);
    await expect(page.locator('.admin-hub-card').first()).toBeVisible();
    await page.locator('.admin-panel .popup-close').click();
    await expect(page.getByRole('button', { name: 'EST. VALUE $45.00' })).toBeVisible();
    releaseFirst();
    await failedRequest;
    await expect(page.locator('.console-header-inline-count')).toHaveText('2 GAMES IN LIBRARY');
    await expect(page.getByRole('button', { name: 'EST. VALUE $45.00' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Retry collection overview' })).toHaveCount(0);
    expect(attempts).toBe(2);
  } finally {
    releaseFirst();
  }
});
