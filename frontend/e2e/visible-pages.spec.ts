import { expect, test } from '@playwright/test';

const items = Array.from({ length: 31 }, (_, index) => ({
  id: index + 1,
  title: `Album ${String(index + 1).padStart(2, '0')}`,
  category: 'Music',
  platform: null,
  genre: 'Rock',
  genres: null,
  year_released: null,
  release_date: null,
  rating: null,
  players: null,
  cooperative: null,
  artist: 'Artist',
  publisher: null,
  format: null,
  region: null,
  cover_image: null,
  spine_image: null,
  disc_image: null,
  tags: null,
  notes: index === 30 ? 'Unique search phrase' : null,
  star_rating: null,
  price_data_json: '{"average":{"standard":{"value":2}}}',
  price_last_fetched_at: null,
}));

function indexItem(item: typeof items[number]) {
  const { format, region, cover_image, spine_image, disc_image, price_data_json, price_last_fetched_at, ...entry } = item;
  return { ...entry, priceValue: 2 };
}

test('loads only visible metadata while searching and paging the full index', async ({ page }) => {
  const requested: number[][] = [];
  await page.route('**/api/collection/index?**', route => route.fulfill({ json: items.map(indexItem) }));
  await page.route('**/api/collection/page?**', route => {
    const ids = new URL(route.request().url()).searchParams.getAll('ids').map(Number);
    requested.push(ids);
    return route.fulfill({ json: ids.map(id => items[id - 1]) });
  });
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/');
  await page.getByRole('button', { name: 'Music', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Open Album 01' })).toBeVisible();
  expect(requested).toEqual([Array.from({ length: 15 }, (_, index) => index + 1)]);
  await expect(page.getByRole('button', { name: 'STANDARD TOTAL $62.00' })).toBeVisible();
  await page.getByRole('button', { name: 'Next page' }).click();
  await expect(page.getByRole('button', { name: 'Open Album 16' })).toBeVisible();
  expect(requested[1]).toEqual(Array.from({ length: 15 }, (_, index) => index + 16));
  await page.getByRole('button', { name: 'Open Album 16' }).click();
  await expect(page.locator('.details-screen')).toBeVisible();
  await page.locator('.details-screen').getByRole('button', { name: 'Close details' }).click();
  await expect(page.getByRole('button', { name: 'Open Album 16' })).toBeVisible();
  await expect(page.locator('.pager-info')).toHaveText('2 / 3');
  await page.getByRole('button', { name: 'Toggle search' }).click();
  await page.getByRole('searchbox', { name: 'Search library' }).fill('unique search phrase');
  await expect(page.getByRole('button', { name: 'Open Album 31' })).toBeVisible();
  expect(requested[requested.length - 1]).toEqual([31]);
});

for (const failure of ['changed title', 'changed price', 'missing item'] as const) {
test(`a ${failure} reports an error and retry reloads the index`, async ({ page }) => {
  let pageRequests = 0;
  let indexRequests = 0;
  await page.route('**/api/collection/index?**', route => {
    indexRequests += 1;
    return route.fulfill({ json: [indexItem(items[0])] });
  });
  await page.route('**/api/collection/page?**', route => {
    pageRequests += 1;
    if (pageRequests === 1 && failure === 'missing item') {
      return route.fulfill({ status: 404 });
    }
    return route.fulfill({ json: [{
      ...items[0],
      title: pageRequests === 1 && failure === 'changed title' ? 'Changed elsewhere' : items[0].title,
      price_data_json: pageRequests === 1 && failure === 'changed price'
        ? '{"average":{"standard":{"value":3}}}' : items[0].price_data_json,
    }] });
  });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/');
  await page.getByRole('button', { name: 'Music', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('Could not load your library');
  await page.getByRole('button', { name: 'Toggle search' }).click();
  await page.getByRole('searchbox', { name: 'Search library' }).fill('nothing matches');
  await expect(page.getByRole('alert')).toContainText('Could not load your library');
  await page.getByRole('button', { name: 'Retry', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Open Album 01' })).toBeVisible();
  expect(indexRequests).toBe(2);
});
}

test('switching to the wish list cancels an in-flight visible page', async ({ page }) => {
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  let started = false;
  await page.addInitScript(() => {
    const original = window.fetch;
    (window as Window & { visiblePageAborted: boolean }).visiblePageAborted = false;
    window.fetch = (input, init) => {
      const url = new URL(typeof input === 'string' ? input : input instanceof URL ? input.href : input.url, location.href);
      if (url.pathname === '/api/collection/page') {
        init?.signal?.addEventListener('abort', () => {
          (window as Window & { visiblePageAborted: boolean }).visiblePageAborted = true;
        }, { once: true });
      }
      return original(input, init);
    };
  });

  await page.route('**/api/collection/index?**', route => route.fulfill({ json: [indexItem(items[0])] }));
  await page.route('**/api/collection/page?**', async route => {
    started = true;
    await gate;
    await route.fulfill({ json: [items[0]] }).catch(() => {});
  });
  try {
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.goto('/');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await expect.poll(() => started).toBe(true);
    await page.getByRole('button', { name: 'Show Music Wish List' }).click();
    await expect.poll(() => page.evaluate(() => (window as Window & { visiblePageAborted: boolean }).visiblePageAborted)).toBe(true);
    await expect(page.getByText('No albums on this wish list yet.')).toBeVisible();
    release();
    await expect(page.getByRole('button', { name: 'Open Album 01' })).toHaveCount(0);
  } finally {
    release();
  }
});

test('history retains the page while the library index reloads', async ({ page }) => {
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  let indexRequests = 0;
  await page.route('**/api/collection/index?**', async route => {
    indexRequests += 1;
    if (indexRequests === 2) await gate;
    await route.fulfill({ json: items.map(indexItem) }).catch(() => {});
  });
  await page.route('**/api/collection/page?**', route => {
    const ids = new URL(route.request().url()).searchParams.getAll('ids').map(Number);
    return route.fulfill({ json: ids.map(id => items[id - 1]) });
  });
  try {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.goto('/');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.getByRole('button', { name: 'Next page' }).click();
    await page.getByRole('button', { name: 'Open Album 16' }).click();
    await expect(page.locator('.details-screen')).toBeVisible();
    await page.goBack();
    await expect.poll(() => indexRequests).toBe(2);
    await expect(page.getByRole('status')).toHaveText('Loading library...');
    release();
    await expect(page.getByRole('button', { name: 'Open Album 16' })).toBeVisible();
    await expect(page.locator('.pager-info')).toHaveText('2 / 3');
  } finally {
    release();
  }
});
