import { test, expect } from '@playwright/test';

const collection = [
  { id: 1, title: 'First game', category: 'Games', platform: 'PlayStation 2', price_data_json: '{"average":{"cib":{"value":15}}}' },
  { id: 2, title: 'Second game', category: 'Games', platform: 'PlayStation 2', price_data_json: '{"average":{"cib":{"value":30}}}' },
  { id: 3, title: 'Album', category: 'Music', platform: null, price_data_json: '{"average":{"cib":{"value":100}}}' },
];

for (const { failure, width } of [
  { failure: 'http', width: 390 },
  { failure: 'network', width: 1024 },
  { failure: 'invalid JSON', width: 1440 },
] as const) {
  test(`console overview reports ${failure} errors and retries at ${width}px`, async ({ page }) => {
    let attempts = 0;
    let releaseFirst = () => {};
    const firstGate = new Promise<void>(resolve => { releaseFirst = resolve; });
    await page.route(/\/api\/media$/, async route => {
      attempts += 1;
      if (attempts === 1) {
        await firstGate;
        if (failure === 'http') {
          await route.fulfill({ status: 503 });
        } else if (failure === 'network') {
          await route.abort();
        } else {
          await route.fulfill({ body: 'not JSON' });
        }
      } else {
        await route.fulfill({ json: collection });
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
      await expect(page.getByRole('button', { name: 'CIB TOTAL LOADING' })).toBeVisible();

      releaseFirst();
      const retry = page.getByRole('button', { name: 'Retry collection overview' });
      await expect(retry).toBeInViewport();
      await expect(idleCount).toHaveText('COLLECTION UNAVAILABLE');
      await expect(page.getByRole('button', { name: 'CIB TOTAL UNAVAILABLE' })).toBeVisible();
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
      await expect(page.getByRole('button', { name: 'CIB TOTAL UNAVAILABLE' })).toBeVisible();
      await expect(retry).toHaveCount(0);
      await page.getByRole('button', { name: 'Show Console Library' }).click();
      await retry.click();
      await expect(idleCount).toHaveText('2 GAMES IN LIBRARY');
      await expect(page.getByRole('button', { name: 'CIB TOTAL $45.00' })).toBeVisible();
      await expect(retry).toHaveCount(0);
      expect(attempts).toBe(2);
    } finally {
      releaseFirst();
    }
  });
}

test('a stale overview failure does not replace a newer successful refresh', async ({ page }) => {
  let attempts = 0;
  let releaseFirst = () => {};
  const firstGate = new Promise<void>(resolve => { releaseFirst = resolve; });
  await page.route(/\/api\/media$/, async route => {
    attempts += 1;
    if (attempts === 1) {
      await firstGate;
      await route.abort();
    } else {
      await route.fulfill({ json: collection });
    }
  });

  try {
    await page.goto('/', { waitUntil: 'domcontentloaded' });
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await expect.poll(() => attempts).toBe(1);
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await expect(page.locator('.admin-hub-card').first()).toBeVisible();
    await page.locator('.admin-panel .popup-close').click();
    await expect(page.getByRole('button', { name: 'CIB TOTAL $45.00' })).toBeVisible();
    const failedRequest = page.waitForEvent('requestfailed', {
      predicate: request => /\/api\/media$/.test(request.url()),
    });
    releaseFirst();
    await failedRequest;
    await expect(page.locator('.console-header-inline-count')).toHaveText('2 GAMES IN LIBRARY');
    await expect(page.getByRole('button', { name: 'CIB TOTAL $45.00' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Retry collection overview' })).toHaveCount(0);
    expect(attempts).toBe(2);
  } finally {
    releaseFirst();
  }
});
