import { test, expect } from '@playwright/test';
import { mockSyncedWishlists } from './mock-synced-wishlists';

test.beforeEach(async ({ context }) => {
  await mockSyncedWishlists(context);
});

async function loginAsAdminInLibrary(page: import('@playwright/test').Page) {
  await page.route('**/api/launchbox/search', route => route.fulfill({ json: { results: [] } }));
  await page.route('**/api/media', route => {
    if (route.request().method() !== 'POST') return route.continue();
    return route.continue({ postData: JSON.stringify({ ...route.request().postDataJSON(), price_data_json: '{}' }) });
  });
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.locator('.boot-option', { hasText: 'Games' }).click();
  await page.locator('.console-card').first().click();

  await page.locator('.admin-launch').click();
  await page.locator('#admin-password').fill('test-admin-password');
  await page.getByRole('button', { name: 'Log In' }).click();
  await expect(page.locator('.admin-hub-card', { hasText: 'System Manager' })).toBeVisible();

  // Close the hub overlay so the "Add Game" toolbar button (rendered outside
  // the admin overlay, only on stage === 'library') is clickable.
  await page.locator('.admin-panel .popup-close').click();
}

test('game search invalidates shortened queries and supports keyboard selection', async ({ page }) => {
  await loginAsAdminInLibrary(page);
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/launchbox/search', async route => {
    const { title } = route.request().postDataJSON();
    if (title === 'Stale') await gate;
    await route.fulfill({ json: { results: [{
      title: title === 'Stale' ? 'Stale Result' : 'God of War',
      platform: 'PlayStation 2', launchbox_url: 'https://gamesdb.launchbox-app.com/games/details/5273',
    }] } });
  });
  await page.route('**/api/launchbox/game-data', route => route.fulfill({ json: { title: 'God of War', data_source: 'launchbox' } }));
  await page.getByRole('button', { name: 'Add Game' }).click();
  const input = page.locator('#admin-item-title');
  try {
    const stale = page.waitForRequest('**/api/launchbox/search');
    await input.fill('Stale');
    await stale;
    await input.fill('S');
    release();
    await expect(page.getByRole('option', { name: /Stale Result/ })).toHaveCount(0);
    await input.fill('God of War [Disc Only]');
    await expect(page.getByRole('option', { name: /God of War/ })).toBeVisible();
    await input.press('ArrowDown');
    await expect(page.getByRole('option', { name: /God of War/ })).toHaveAttribute('aria-selected', 'true');
    await input.press('Enter');
    await expect(input).toHaveValue('God of War [Disc Only]');
    await expect(page.locator('.admin-status')).toContainText('Game data loaded');
  } finally {
    release();
  }
});

test('changing platform invalidates game suggestions and reports a provider outage', async ({ page }) => {
  await loginAsAdminInLibrary(page);
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  let oldRequested = false;
  await page.route('**/api/launchbox/search', async route => {
    const body = route.request().postDataJSON();
    if (body.platform === 'PlayStation 2') {
      oldRequested = true;
      await gate;
      return route.fulfill({ json: { results: [{
        title: 'Old Platform Result', platform: 'PlayStation 2',
        launchbox_url: 'https://gamesdb.launchbox-app.com/games/details/1',
      }] } });
    }
    return route.fulfill({ status: 503, json: { detail: 'Game provider unavailable.' } });
  });
  try {
    await page.getByRole('button', { name: 'Add Game' }).click();
    await page.locator('#admin-platform').selectOption({ label: 'PlayStation 2' });
    await page.locator('#admin-item-title').fill('Example Game');
    await expect.poll(() => oldRequested).toBe(true);
    await page.locator('#admin-platform').selectOption({ label: 'PlayStation 3' });
    release();
    await expect(page.getByRole('option', { name: /Old Platform Result/ })).toHaveCount(0);
    await expect(page.getByRole('alert').filter({ hasText: 'Game provider unavailable.' })).toBeVisible();
  } finally {
    release();
  }
});

test('changing platform while game details load preserves the current draft', async ({ page }) => {
  await loginAsAdminInLibrary(page);
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  let requested = false;
  await page.route('**/api/launchbox/game-data', async route => {
    requested = true;
    await gate;
    await route.fulfill({ json: { title: 'Old Platform Result', notes: 'Stale overview', data_source: 'launchbox' } });
  });
  try {
    await page.getByRole('button', { name: 'Add Game' }).click();
    await page.locator('#admin-platform').selectOption({ label: 'PlayStation 2' });
    await page.locator('#admin-item-title').fill('Example Game');
    await page.getByRole('button', { name: 'Fetch Game Data' }).click();
    await expect.poll(() => requested).toBe(true);
    await page.locator('#admin-platform').selectOption({ label: 'PlayStation 3' });
    release();
    await expect(page.locator('.admin-form')).toContainText('fetched data was not applied');
    await expect(page.locator('#admin-item-title')).toHaveValue('Example Game');
    await expect(page.locator('#admin-platform')).toHaveValue('PlayStation 3');
    await expect(page.locator('#admin-notes')).toHaveValue('');
  } finally {
    release();
  }
});

test('changing artist invalidates in-flight album suggestions and shows provider errors', async ({ page }) => {
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  let oldRequested = false;
  await page.route('**/api/deezer/search', async route => {
    const body = route.request().postDataJSON();
    if (body.artist === 'Original Artist') {
      oldRequested = true;
      await gate;
      return route.fulfill({ json: { results: [{ title: 'Stale Album', artist: 'Original Artist', album_id: 1 }] } });
    }
    return route.fulfill({ status: 503, json: { detail: 'Album provider unavailable.' } });
  });
  try {
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-panel .popup-close').click();
    await page.getByRole('button', { name: 'Add Album' }).click();
    await page.locator('#admin-item-title').fill('Discovery');
    await page.locator('#admin-artist').fill('Original Artist');
    await expect.poll(() => oldRequested).toBe(true);
    await page.locator('#admin-artist').fill('New Artist');
    release();
    await expect(page.getByRole('option', { name: /Stale Album/ })).toHaveCount(0);
    await expect(page.getByRole('alert').filter({ hasText: 'Album provider unavailable.' })).toBeVisible();
  } finally {
    release();
  }
});

for (const changedField of ['artist', 'notes'] as const) {
test(`changing ${changedField} while music details load leaves the current draft unchanged`, async ({ page }) => {
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  let requested = false;
  await page.route('**/api/deezer/search', route => route.fulfill({ json: { results: [] } }));
  await page.route('**/api/deezer/music-data', async route => {
    requested = true;
    await gate;
    await route.fulfill({ json: { title: 'Discovery', artist: 'Old Artist', genre: 'Electronic', notes: 'Stale notes' } });
  });
  try {
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-panel .popup-close').click();
    await page.getByRole('button', { name: 'Add Album' }).click();
    await page.locator('#admin-item-title').fill('Discovery');
    await page.locator('#admin-artist').fill('Old Artist');
    await page.getByRole('button', { name: 'Fetch Music Data' }).click();
    await expect.poll(() => requested).toBe(true);
    if (changedField === 'artist') await page.locator('#admin-artist').fill('New Artist');
    else await page.locator('#admin-notes').fill('Personal note');
    release();
    await expect(page.locator('.admin-form')).toContainText('fetched data was not applied');
    await expect(page.locator('#admin-artist')).toHaveValue(changedField === 'artist' ? 'New Artist' : 'Old Artist');
    await expect(page.locator('#admin-notes')).toHaveValue(changedField === 'notes' ? 'Personal note' : '');
  } finally {
    release();
  }
});
}

test('a failed pressing cover is reported and cannot be applied', async ({ page }) => {
  const releaseId = 'f31f2430-2d53-45f5-9c2c-bd83ea57e48a';
  await page.route('**/api/deezer/search', route => route.fulfill({ json: { results: [] } }));
  await page.route('**/broken-cover.jpg', route => route.abort());
  await page.route('**/api/music/releases/search', route => route.fulfill({ json: { results: [{
    release_id: releaseId, title: 'Discovery', artist: 'Daft Punk', date: '', country: '', edition: 'Blue vinyl',
  }] } }));
  await page.route('**/api/music/releases/data', route => route.fulfill({ json: {
    title: 'Discovery', artist: 'Daft Punk', genre: '', release_date: null, year_released: null,
    notes: 'Release notes', images: ['https://example.com/broken-cover.jpg'],
    source_url: `https://musicbrainz.org/release/${releaseId}`, status_note: '',
  } }));
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Music', exact: true }).click();
  await page.locator('.admin-launch').click();
  await page.locator('#admin-password').fill('test-admin-password');
  await page.getByRole('button', { name: 'Log In' }).click();
  await page.locator('.admin-panel .popup-close').click();
  await page.getByRole('button', { name: 'Add Album' }).click();
  await page.locator('#admin-item-title').fill('Discovery');
  await page.locator('#admin-artist').fill('Daft Punk');
  await page.getByRole('button', { name: 'Search vinyl releases' }).click();
  await page.locator('.release-results').getByRole('button', { name: /Blue vinyl/ }).click();
  await expect(page.getByRole('status').filter({ hasText: 'artwork could not be loaded' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Select this release cover' })).toBeDisabled();
  await page.getByRole('button', { name: 'Apply release to draft' }).click();
  await expect(page.locator('.admin-loaded-art-preview--empty')).toBeVisible();
  await expect(page.locator('#admin-notes')).toHaveValue('Release notes');
});

for (const wishlist of [false, true]) {
  test(`vinyl pressing selection preserves titles and updates only the ${wishlist ? 'wish list' : 'owned'} draft`, async ({ page }) => {
    const releaseId = 'f31f2430-2d53-45f5-9c2c-bd83ea57e48a';
    const sourceUrl = `https://musicbrainz.org/release/${releaseId}`;
    const image = 'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>';
    await page.route('**/api/deezer/search', route => route.fulfill({ json: { results: [] } }));
    await page.route('**/api/music/releases/search', route => {
      const { page: resultPage, source } = route.request().postDataJSON();
      expect(source).toBe('musicbrainz');
      return route.fulfill({ json: resultPage === 1
        ? { results: [{ release_id: 'other', title: 'Discovery', edition: 'Other pressing' }], has_more: true }
        : { results: [{
          release_id: releaseId, title: 'Discovery', artist: 'Daft Punk', date: '2021', country: 'US',
          edition: 'Limited blue vinyl', source: 'musicbrainz', label: 'Virgin', catalog_number: 'V123',
        }], has_more: false } });
    });
    await page.route('**/api/music/releases/data', route => route.fulfill({ json: {
      title: 'Discovery', artist: 'Daft Punk', genre: 'Synth-pop, Electronic', release_date: '2021-01-01',
      year_released: 2021, notes: `Release: ${sourceUrl}\nLimited blue vinyl\nTrack listing:\n1. One More Time`,
      images: [image], source_url: sourceUrl, status_note: '', edition: 'Limited blue vinyl',
      suggested_tags: ['Limited Edition', 'Blue'],
    } }));
    let savedId: number | undefined;
    let writes = 0;
    page.on('request', request => { if (request.url().endsWith('/api/media') && request.method() === 'POST') writes += 1; });
    await page.route('**/api/media', route => {
      if (route.request().method() !== 'POST') return route.continue();
      return route.continue({ postData: JSON.stringify({ ...route.request().postDataJSON(), price_data_json: '{}' }) });
    });
    const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
    const headers = { Authorization: `Bearer ${(await login.json()).token}` };
    try {
      await page.goto('/');
      await page.locator('.boot-screen').press('Space');
      await page.getByRole('button', { name: 'Music', exact: true }).click();
      await page.locator('.admin-launch').click();
      await page.locator('#admin-password').fill('test-admin-password');
      await page.getByRole('button', { name: 'Log In' }).click();
      await expect(page.locator('.admin-hub-card').first()).toBeVisible();
      await page.locator('.admin-panel .popup-close').click();
      if (wishlist) await page.getByRole('button', { name: 'Show Music Wish List' }).click();
      await page.getByRole('button', { name: 'Add Album' }).click();
      await page.locator('#admin-item-title').fill('Discovery [Limited Blue Vinyl]');
      await page.locator('#admin-artist').fill('Daft Punk');
      await expect(page.getByLabel('Release source')).toHaveValue('discogs');
      await page.getByLabel('Release source').selectOption('musicbrainz');
      await page.locator('#admin-tags').fill('Signed');
      await page.getByLabel('Custom music genre').fill('French House');
      await page.getByRole('button', { name: 'Add genre', exact: true }).click();
      const previousNotes = 'My copy is signed.\n\nRelease: https://www.discogs.com/release/123';
      await page.locator('#admin-notes').fill(previousNotes);
      await page.getByRole('button', { name: 'Search vinyl releases' }).click();
      await page.getByRole('button', { name: 'Load more releases' }).click();
      await expect(page.locator('.release-results')).toContainText('V123');
      await page.locator('.release-results').getByRole('button', { name: /Limited blue vinyl/ }).click();
      await expect(page.getByRole('checkbox', { name: 'Limited Edition' })).not.toBeChecked();
      await page.getByRole('checkbox', { name: 'Limited Edition' }).check();
      await expect(page.getByRole('alert').filter({ hasText: 'Remove the existing Release link' })).toBeVisible();
      await expect(page.getByRole('button', { name: 'Apply release to draft' })).toBeDisabled();
      await expect(page.locator('#admin-notes')).toHaveValue(previousNotes);
      await page.locator('#admin-notes').fill('My copy is signed.');
      await page.getByRole('button', { name: 'Apply release to draft' }).click();
      await expect(page.locator('#admin-item-title')).toHaveValue('Discovery [Limited Blue Vinyl]');
      await expect(page.locator('#admin-tags')).toHaveValue('Signed, Limited Edition');
      await expect(page.getByLabel('Selected music genres')).toContainText('French House');
      await expect(page.getByLabel('Selected music genres')).toContainText('Synth-pop');
      await expect(page.getByLabel('Selected music genres')).toContainText('Electronic');
      await expect(page.locator('#admin-notes')).toHaveValue(`My copy is signed.\n\nRelease: ${sourceUrl}\nLimited blue vinyl\nTrack listing:\n1. One More Time`);
      await page.getByRole('button', { name: 'Apply release to draft' }).click();
      await expect(page.locator('#admin-notes')).toHaveValue(`My copy is signed.\n\nRelease: ${sourceUrl}\nLimited blue vinyl\nTrack listing:\n1. One More Time`);
      expect(writes).toBe(0);
      if (!wishlist) {
        const creation = page.waitForResponse(response => response.url().endsWith('/api/media') && response.request().method() === 'POST');
        await page.getByRole('button', { name: 'Create Item', exact: true }).click();
        const response = await creation;
        expect(response.ok()).toBeTruthy();
        const saved = await response.json();
        savedId = saved.id;
        expect(saved).toMatchObject({ title: 'Discovery [Limited Blue Vinyl]', cover_image: image, year_released: 2021 });
        expect(saved).toMatchObject({ genre: 'French House', genres: 'French House, Synth-pop, Electronic', tags: 'Signed, Limited Edition' });
        expect(saved.notes).toContain(sourceUrl);
      } else {
        await page.getByRole('button', { name: 'Create Wish List Item' }).click();
        await expect(page.locator('.admin-status')).toBeVisible();
        await page.locator('.admin-panel .popup-close').click();
        await page.getByRole('button', { name: 'Open Discovery [Limited Blue Vinyl]' }).click();
        await expect(page.locator('.details-screen')).toContainText('My copy is signed.');
        await expect(page.locator('.details-screen')).toContainText('Limited Edition');
        await expect(page.locator('.details-screen')).toContainText('Synth-pop');
        expect(writes).toBe(0);
      }
    } finally {
      if (savedId) await page.request.delete(`/api/media/${savedId}`, { headers });
    }
  });
}

test('admin can create, find, and delete a game entry', async ({ page }) => {
  const title = `Playwright Test Game ${Date.now()}`;

  await loginAsAdminInLibrary(page);

  await page.getByRole('button', { name: 'Add Game' }).click();
  await expect(page.locator('#admin-item-title')).toBeVisible();

  await page.locator('#admin-item-title').fill(title);
  await page.locator('#admin-game-genres').selectOption('Action');
  await page.getByRole('button', { name: 'Create Item' }).click();

  await expect(page.locator('.admin-status')).toBeVisible();

  // Reopen the hub and go to Library Manager to find + delete the new entry.
  await page.locator('.admin-panel .popup-close').click();
  await page.locator('.admin-launch').click();
  await page.locator('.admin-hub-card', { hasText: 'Library Manager' }).click();
  await page.locator('.search-input-unified').fill(title);

  const row = page.locator('.admin-row', { hasText: title });
  await expect(row).toBeVisible();
  await row.getByRole('button', { name: 'Delete' }).click();

  await expect(page.locator('.confirm-panel')).toContainText(`Delete "${title}" from the library?`);
  await expect(page.locator('.confirm-panel .popup-close')).toBeFocused();
  await page.keyboard.press('Shift+Tab');
  await expect(page.locator('.confirm-panel').getByRole('button', { name: 'Delete' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(row.getByRole('button', { name: 'Delete' })).toBeFocused();
  await row.getByRole('button', { name: 'Delete' }).click();
  await page.locator('.confirm-panel').getByRole('button', { name: 'Delete' }).click();

  await expect(page.locator('.admin-row', { hasText: title })).toHaveCount(0);
});

async function deleteCreatedMedia(page: import('@playwright/test').Page, ids: number[]) {
  if (ids.length === 0) return;
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  for (const id of ids) {
    const response = await page.request.delete(`/api/media/${id}`, { headers });
    expect(response.ok()).toBeTruthy();
  }
}

test('create form focuses the title and saves consecutive games without leaving the form', async ({ page }) => {
  const createdIds: number[] = [];
  try {
    await loginAsAdminInLibrary(page);
    await page.getByRole('button', { name: 'Add Game', exact: true }).click();
    const title = page.locator('#admin-item-title');
    await expect(title).toBeFocused();
    const defaultPlatform = await page.locator('#admin-platform').inputValue();

    await title.fill('Quick Add Game One');
    await page.locator('#admin-game-genres').selectOption('Action');
    const firstCreation = page.waitForResponse(response =>
      response.url().endsWith('/api/media') && response.request().method() === 'POST');
    await page.getByRole('button', { name: 'Save & Add Another' }).click();
    const firstResponse = await firstCreation;
    expect(firstResponse.ok()).toBeTruthy();
    createdIds.push((await firstResponse.json()).id);
    await expect(title).toHaveValue('');
    await expect(title).toBeFocused();
    await expect(page.locator('.admin-status')).toContainText('Ready for another');
    await expect(page.locator('#admin-platform')).toHaveValue(defaultPlatform);

    await title.fill('Quick Add Game Two');
    await page.locator('#admin-game-genres').selectOption('Action');
    const secondCreation = page.waitForResponse(response =>
      response.url().endsWith('/api/media') && response.request().method() === 'POST');
    await page.getByRole('button', { name: 'Create Item' }).click();
    const secondResponse = await secondCreation;
    expect(secondResponse.ok()).toBeTruthy();
    createdIds.push((await secondResponse.json()).id);
    await expect(page.locator('.admin-status')).toContainText('Item added');
    expect(createdIds).toHaveLength(2);
  } finally {
    await deleteCreatedMedia(page, createdIds);
  }
});

test('admin can create, find, and delete a music entry', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const title = `Playwright Test Album ${Date.now()}`;
  let id: number | undefined;
  await page.route('**/api/deezer/search', route => route.fulfill({ json: { results: [] } }));
  await page.route('**/api/media', route => {
    if (route.request().method() !== 'POST') return route.continue();
    return route.continue({ postData: JSON.stringify({ ...route.request().postDataJSON(), price_data_json: '{}' }) });
  });
  try {
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await expect(page.locator('.admin-hub-card').first()).toBeVisible();
    await page.locator('.admin-panel .popup-close').click();
    await page.getByRole('button', { name: 'Add Album' }).click();
    await page.locator('#admin-item-title').fill(title);
    await page.locator('#admin-artist').fill('Test Artist');
    await page.locator('#admin-music-genre').selectOption('Rock');
    const creation = page.waitForResponse(response =>
      response.url().endsWith('/api/media') && response.request().method() === 'POST');
    await page.getByRole('button', { name: 'Create Item' }).click();
    const response = await creation;
    expect(response.ok()).toBeTruthy();
    id = (await response.json()).id;
    await expect(page.locator('.admin-status')).toBeVisible();
    await page.locator('.admin-panel .popup-close').click();
    await page.locator('.admin-launch').click();
    await page.locator('.admin-hub-card', { hasText: 'Library Manager' }).click();
    await page.locator('.admin-tabs').first().getByRole('button', { name: 'Music', exact: true }).click();
    await page.locator('.search-input-unified').fill(title);
    const row = page.locator('.admin-row', { hasText: title });
    await expect(row).toBeVisible();
    await row.getByRole('button', { name: 'Delete' }).click();
    await page.locator('.confirm-panel').getByRole('button', { name: 'Delete' }).click();
    await expect(row).toHaveCount(0);
    expect((await page.request.get(`/api/media/${id}`)).status()).toBe(404);
  } finally {
    if (id) await page.request.delete(`/api/media/${id}`, { headers });
  }
});

test('music creation supports consecutive albums without returning to the manager', async ({ page }) => {
  const createdIds: number[] = [];
  await page.route('**/api/deezer/search', route => route.fulfill({ json: { results: [] } }));
  await page.route('**/api/media', route => {
    if (route.request().method() !== 'POST') return route.continue();
    return route.continue({ postData: JSON.stringify({ ...route.request().postDataJSON(), price_data_json: '{}' }) });
  });
  try {
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-panel .popup-close').click();
    await page.getByRole('button', { name: 'Add Album', exact: true }).click();

    const title = page.locator('#admin-item-title');
    await expect(title).toBeFocused();
    await title.fill('Quick Add Album One');
    await page.locator('#admin-artist').fill('Test Artist');
    await page.locator('#admin-music-genre').selectOption('Rock');
    const firstCreation = page.waitForResponse(response =>
      response.url().endsWith('/api/media') && response.request().method() === 'POST');
    await page.getByRole('button', { name: 'Save & Add Another' }).click();
    const firstResponse = await firstCreation;
    expect(firstResponse.ok()).toBeTruthy();
    createdIds.push((await firstResponse.json()).id);
    await expect(title).toHaveValue('');
    await expect(title).toBeFocused();

    await title.fill('Quick Add Album Two');
    await page.locator('#admin-artist').fill('Test Artist');
    await page.locator('#admin-music-genre').selectOption('Rock');
    const secondCreation = page.waitForResponse(response =>
      response.url().endsWith('/api/media') && response.request().method() === 'POST');
    await page.getByRole('button', { name: 'Create Item' }).click();
    const secondResponse = await secondCreation;
    expect(secondResponse.ok()).toBeTruthy();
    createdIds.push((await secondResponse.json()).id);
    await expect(page.locator('.admin-status')).toContainText('Item added');
    expect(createdIds).toHaveLength(2);
  } finally {
    await deleteCreatedMedia(page, createdIds);
  }
});

for (const kind of ['games', 'music'] as const) {
  test(`editing owned ${kind} preserves metadata and allows artwork removal`, async ({ page }) => {
    const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
    const headers = { Authorization: `Bearer ${(await login.json()).token}` };
    const image = 'data:image/png;base64,iVBORw0KGgo=';
    const initialPrice = '{"price":10}';
    const latestPrice = '{"price":20}';
    const item = {
      title: kind === 'games' ? 'iCO Metadata Game' : 'mIx Metadata Album',
      category: kind === 'games' ? 'Games' : 'Music',
      platform: kind === 'games' ? 'PlayStation 2' : 'CD',
      genre: kind === 'games' ? 'Action' : 'Rock',
      genres: kind === 'games' ? null : 'Rock, Pop',
      year_released: 2001, release_date: null,
      rating: kind === 'games' ? null : 'E', players: kind === 'games' ? null : 2,
      cooperative: kind === 'games' ? null : 'Yes',
      artist: 'Original Artist', publisher: kind === 'games' ? 'Label One; Label Two' : 'Record Label',
      format: 'Disc', region: 'US', tags: 'favorite', notes: 'original notes',
      cover_image: image, spine_image: image, disc_image: image, star_rating: 4,
      price_data_json: initialPrice, price_last_fetched_at: '2025-01-02T03:04:05Z',
    };
    const created = await page.request.post('/api/media', { headers, data: item });
    expect(created.ok()).toBeTruthy();
    const id = (await created.json()).id;
    try {
      await page.goto('/');
      await page.locator('.boot-screen').press('Space');
      await page.getByRole('button', { name: 'Games', exact: true }).click();
      await page.locator('.admin-launch').click();
      await page.locator('#admin-password').fill('test-admin-password');
      await page.getByRole('button', { name: 'Log In' }).click();
      await page.locator('.admin-hub-card', { hasText: 'Library Manager' }).click();
      await page.locator('.admin-tabs').first().getByRole('button', {
        name: kind === 'games' ? 'Games' : 'Music', exact: true,
      }).click();
      await page.locator('.admin-row', { hasText: item.title }).getByRole('button', { name: 'Edit' }).click();

      const updatedPrice = await page.request.put(`/api/media/${id}`, {
        headers,
        data: {
          title: item.title, category: item.category, genre: item.genre,
          price_data_json: latestPrice, price_last_fetched_at: '2025-02-03T04:05:06Z',
        },
      });
      expect(updatedPrice.ok()).toBeTruthy();
      await page.locator('#admin-notes').fill('updated notes');
      await page.locator('.admin-form').getByRole('button', { name: 'Save Changes' }).click();
      await expect.poll(async () => (await (await page.request.get(`/api/media/${id}`)).json()).notes).toBe('updated notes');
      let saved = await (await page.request.get(`/api/media/${id}`)).json();
      expect(saved).toMatchObject({
        ...item, notes: 'updated notes', price_data_json: latestPrice,
        price_last_fetched_at: '2025-02-03T04:05:06Z',
      });

      await page.locator('.admin-row', { hasText: item.title }).getByRole('button', { name: 'Edit' }).click();
      await page.locator(kind === 'games' ? '#admin-release-date' : '#admin-music-release-date').fill('2005-04-03');
      for (const label of kind === 'games' ? ['Box Art', 'Disc/Cart Art', 'Spine Art'] : ['Album Art']) {
        await page.locator('.admin-loaded-art-item', { hasText: label }).getByRole('button', { name: 'Delete' }).click();
      }
      await page.locator('.admin-form').getByRole('button', { name: 'Save Changes' }).click();
      await expect.poll(async () => (await (await page.request.get(`/api/media/${id}`)).json()).release_date).toBe('2005-04-03');
      saved = await (await page.request.get(`/api/media/${id}`)).json();
      expect(saved).toMatchObject({
        year_released: 2005, cover_image: null,
        spine_image: kind === 'games' ? null : image,
        disc_image: kind === 'games' ? null : image,
        price_data_json: latestPrice,
      });
    } finally {
      await page.request.delete(`/api/media/${id}`, { headers });
    }
  });
}

test('embedded artwork renders and remains intact when saving a rating', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const image = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC';
  const created = await page.request.post('/api/media', { headers, data: {
    title: 'Artwork Rating Album', category: 'Music', genre: 'Rock',
    cover_image: image, price_data_json: '{}',
  } });
  expect(created.ok()).toBeTruthy();
  const id = (await created.json()).id;
  try {
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.goto('/');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    const card = page.getByRole('button', { name: 'Open Artwork Rating Album' });
    const artwork = card.locator('img');
    await expect(artwork).toHaveAttribute('src', `/api/media/${id}/artwork/cover_image`);
    await expect.poll(() => artwork.evaluate((element: HTMLImageElement) => element.naturalWidth)).toBeGreaterThan(0);
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.getByRole('button', { name: 'Close admin panel' }).click();
    await card.click();
    await page.getByRole('group', { name: 'Set star rating' }).getByRole('button', { name: '5 stars' }).click();
    await page.locator('.details-screen').getByRole('button', { name: 'Save Changes' }).click();
    await expect.poll(async () => (await (await page.request.get(`/api/media/${id}`)).json()).star_rating).toBe(5);
    const saved = await (await page.request.get(`/api/media/${id}`)).json();
    expect(saved.cover_image).toBe(image);
  } finally {
    await page.request.delete(`/api/media/${id}`, { headers });
  }
});

for (const wishlist of [false, true]) {
  test(`music data fetch uses the right album ID in the ${wishlist ? 'wish list' : 'library'}`, async ({ page }) => {
    await page.route('**/api/deezer/search', route => route.fulfill({
      json: { results: [{ title: 'Discovery', artist: 'Daft Punk', album_id: 42 }] },
    }));
    await page.route('**/api/deezer/music-data', route => route.fulfill({
      json: { title: 'Discovery', artist: 'Daft Punk' },
    }));

    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.locator('.boot-option', { hasText: 'Music' }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await expect(page.locator('.admin-hub-card', { hasText: 'Library Manager' })).toBeVisible();
    await page.locator('.admin-panel .popup-close').click();

    if (wishlist) {
      await page.getByRole('button', { name: 'Show Music Wish List' }).click();
    }
    await page.getByRole('button', { name: 'Add Album' }).click();
    await page.locator('#admin-item-title').fill('Discovery');
    await page.locator('#admin-artist').fill('Daft Punk');

    // Late suggestions shift the button, so wait for them before clicking it.
    const suggestion = page.locator('.admin-title-suggestion', { hasText: 'Discovery' });
    await expect(suggestion).toBeVisible();
    const manualRequest = page.waitForRequest('**/api/deezer/music-data');
    await page.getByRole('button', { name: 'Fetch Music Data' }).click();
    expect((await manualRequest).postDataJSON()).toEqual({
      title: 'Discovery', artist: 'Daft Punk', album_id: null,
    });

    await page.locator('#admin-item-title').fill('Discovery ');
    await expect(suggestion).toBeVisible();
    const suggestionRequest = page.waitForRequest('**/api/deezer/music-data');
    await suggestion.click();
    expect((await suggestionRequest).postDataJSON()).toEqual({
      title: 'Discovery', artist: 'Daft Punk', album_id: 42,
    });
  });
}

for (const wishlist of [false, true]) {
  test(`album art selection contains focus and restores it in the ${wishlist ? 'wish list' : 'library'}`, async ({ page }) => {
    const image = 'data:image/png;base64,iVBORw0KGgo=';
    await page.route('**/api/deezer/search', route => route.fulfill({ json: { results: [] } }));
    await page.route('**/api/discogs/music-art-options', route => route.fulfill({
      json: { options_by_source: { discogs: [image], deezer: [] } },
    }));
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await expect(page.locator('.admin-hub-card')).toHaveCount(4);
    await page.locator('.admin-panel .popup-close').click();
    if (wishlist) await page.getByRole('button', { name: 'Show Music Wish List' }).click();
    await page.getByRole('button', { name: 'Add Album' }).click();
    await page.locator('#admin-item-title').fill('Artwork Test');
    await page.locator('#admin-artist').fill('Test Artist');
    const opener = page.getByRole('button', { name: 'Choose album art from Discogs and Deezer' });
    await opener.click();
    const dialog = page.getByRole('dialog', { name: 'Choose Album Art' });
    const close = dialog.getByRole('button', { name: 'Close art selector' });
    const option = dialog.getByRole('button', { name: 'Select Discogs Album Art option 1' });
    await expect(close).toBeFocused();
    await expect(option).toBeVisible();
    await page.keyboard.press('Shift+Tab');
    await expect(option).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(dialog).toHaveCount(0);
    await expect(opener).toBeFocused();
    await expect(opener.locator('img')).toHaveAttribute('src', image);
  });
}

test('owned price refresh rejects another item and preserves the current item fields', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const title = 'Owned Price Album';
  const created = await page.request.post('/api/media', { headers, data: {
    title, category: 'Music', genre: 'Rock', artist: 'Test Artist',
    price_data_json: '{"average":{"standard":{"value":25}}}',
    price_last_fetched_at: '2025-02-03T04:05:06Z',
  } });
  expect(created.ok()).toBeTruthy();
  const id = (await created.json()).id;
  let attempts = 0;
  await page.route(`**/api/pricing/fetch/${id}`, route => {
    attempts += 1;
    return route.fulfill({ json: {
      id: attempts === 1 ? id + 1000 : id, title: 'Unexpected Title',
      price_data_json: '{"average":{"standard":{"value":40}}}',
      price_last_fetched_at: '2026-03-04T05:06:07Z',
    } });
  });
  try {
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await expect(page.locator('.admin-hub-card').first()).toBeVisible();
    await page.locator('.admin-panel .popup-close').click();
    await page.getByRole('button', { name: `Open ${title}` }).click();
    await page.getByRole('button', { name: 'Expand price details' }).click();
    const price = page.locator('.details-price');
    await page.getByRole('button', { name: 'Fetch Price Data' }).click();
    await expect(price).toContainText('Could not fetch price data');
    await expect(price).toContainText('$25.00');
    await page.getByRole('button', { name: 'Fetch Price Data' }).click();
    await expect(price).toContainText('Price data updated');
    await expect(price).toContainText('$40.00');
    await expect(page.locator('.details-screen')).toContainText(title);
    await expect(page.locator('.details-screen')).not.toContainText('Unexpected Title');
  } finally {
    await page.request.delete(`/api/media/${id}`, { headers });
  }
});

test('the edit tab sets the owned edition and a hand-entered price', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const title = 'Edition Price Album';
  const created = await page.request.post('/api/media', { headers, data: {
    title, category: 'Music', genre: 'Rock', artist: 'Test Artist',
    price_data_json: '{"source":"discogs","average":{"standard":{"value":25},"limited":{"value":40}}}',
  } });
  expect(created.ok()).toBeTruthy();
  const id = (await created.json()).id;
  try {
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await expect(page.locator('.admin-hub-card').first()).toBeVisible();
    await page.locator('.admin-panel .popup-close').click();
    await page.getByRole('button', { name: `Open ${title}` }).click();
    await page.locator('.details-screen').getByRole('button', { name: 'Edit', exact: true }).click();
    await page.getByLabel('Edition I own').selectOption('repress');
    await page.getByLabel('Repress price ($)').fill('18.5');
    await page.locator('.admin-form').getByRole('button', { name: 'Save Changes' }).click();
    await expect(page.locator('.admin-form')).toHaveCount(0);
    await page.getByRole('button', { name: 'Expand price details' }).click();
    const price = page.locator('.details-price');
    await expect(price).toContainText('Price you entered');
    await expect(price.locator('.details-price-range')).toHaveText('$18.50');
    const saved = (await (await page.request.get('/api/media')).json()).find((item: { id: number }) => item.id === id);
    expect(saved.owned_edition).toBe('repress');
    expect(JSON.parse(saved.price_data_json)).toMatchObject({
      manual: { repress: 18.5 }, average: { standard: { value: 25 } },
    });
    const index = await (await page.request.get('/api/collection/index?category=Music')).json();
    expect(JSON.stringify(index)).toContain('"priceValue":18.5');
  } finally {
    await page.request.delete(`/api/media/${id}`, { headers });
  }
});

test('price history is charted per source and accepts logged prices, and wish list items keep an edition', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const title = 'Charted Price Album';
  // Relative dates: prices older than a year are rejected.
  const daysAgo = (days: number) => new Date(Date.now() - days * 86_400_000).toISOString().slice(0, 10);
  const soldLine = new Date(Date.now() - 20 * 86_400_000)
    .toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' });
  const created = await page.request.post('/api/media', { headers, data: {
    title, category: 'Music', genre: 'Rock', artist: 'Test Artist',
    price_data_json: JSON.stringify({
      source: 'discogs', average: { standard: { value: 25 } },
      markets: { ebay: { fetched_at: `${daysAgo(3)}T00:00:00Z`, active: { standard: { value: 31, low: 20, count: 4 } }, sold: {} } },
    }),
  } });
  expect(created.ok()).toBeTruthy();
  const id = (await created.json()).id;
  try {
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await expect(page.locator('.admin-hub-card').first()).toBeVisible();
    await page.locator('.admin-panel .popup-close').click();
    await page.getByRole('button', { name: `Open ${title}` }).click();
    await page.getByRole('button', { name: 'Expand price details' }).click();

    await page.getByRole('tab', { name: 'eBay' }).click();
    const panel = page.getByRole('tabpanel');
    await expect(panel).toContainText('$31.00');
    await expect(panel).toContainText('4 listings, from $20.00');
    const form = page.getByRole('form', { name: 'Log a price' });
    for (const [date, value] of [[daysAgo(60), '22'], [daysAgo(30), '28']]) {
      await form.getByLabel('Price ($)').fill(value);
      await form.getByLabel('Date').fill(date);
      await form.getByRole('button', { name: 'Log price' }).click();
      await expect(panel).toContainText(`$${value}.00`);
    }
    await expect(panel.locator('.price-chart circle')).toHaveCount(2);
    await panel.getByLabel('Price type').selectOption('asking');
    await expect(panel).toContainText('No prices match these filters.');
    await panel.getByLabel('Price type').selectOption('');

    await page.getByRole('tab', { name: 'Discogs' }).click();
    await expect(panel.locator('.price-chart')).toHaveCount(0);
    await page.getByRole('tab', { name: 'eBay' }).click();
    await panel.getByText('Recorded prices (2)').click();
    await panel.getByRole('button', { name: `Delete ${daysAgo(60)} Standard price` }).click();
    await expect(panel.locator('.price-chart circle')).toHaveCount(1);

    await expect(page.locator('.details-price-fetched')).toContainText('may be out of date');
    await panel.getByText('Paste sold results').click();
    await panel.getByLabel('Copied sold results').fill(
      [`Sold  ${soldLine}`, 'Test Artist Charted Price Album Vinyl LP', 'Pre-Owned', '$40.00', '+$5.00 shipping'].join('\n'),
    );
    await panel.getByRole('button', { name: 'Save 1 price' }).click();
    await expect(panel.locator('.price-chart circle')).toHaveCount(2);

    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.getByRole('button', { name: 'Show Music Wish List' }).click();
    await page.getByRole('button', { name: 'Add Album' }).click();
    await page.locator('#admin-item-title').fill('Wished Pressing');
    await page.locator('#admin-artist').fill('Test Artist');
    await page.locator('#admin-music-genre').selectOption({ index: 1 });
    await page.getByLabel('Edition I own').selectOption('limited');
    await page.getByLabel('Limited price ($)').fill('44');
    await page.locator('#admin-price-barcode').fill('0 12345-67890 5');
    await page.locator('#admin-price-target').fill('50');
    await page.locator('.admin-form').getByRole('button', { name: 'Create Wish List Item' }).click();
    await expect.poll(async () => {
      const saved = await page.evaluate(() => JSON.parse(localStorage.getItem('ps2-music-wishlist-coordinated-v1') || '{}')
        .synced?.find((entry: { item: { title?: string } | null }) => entry.item?.title === 'Wished Pressing')?.item);
      if (!saved) return saved;
      const prices = JSON.parse(saved.price_data_json);
      return [saved.owned_edition, prices.manual.limited, prices.barcode, prices.target];
    }).toEqual(['limited', 44, '012345678905', 50]);
    await expect(page.getByRole('button', { name: 'Open Wished Pressing' }).locator('.library-target-badge')).toBeVisible();

    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.getByRole('button', { name: /Fetch Tools/ }).click();
    await expect(page.getByRole('button', { name: 'Fetch Out of Date' }).first()).toBeVisible();
    await expect(page.locator('.fetch-tool-stale').last()).toContainText('older than 30 days');
    await page.getByRole('button', { name: 'Show value over time' }).click();
    await expect(page.getByRole('img', { name: 'Collection value over time' })).toBeVisible();
    const download = page.waitForEvent('download');
    await page.getByRole('button', { name: 'Export price history (CSV)' }).click();
    expect((await download).suggestedFilename()).toBe('price-history.csv');
  } finally {
    await page.request.delete(`/api/media/${id}`, { headers });
  }
});

for (const outcome of ['lost response', 'server error', 'malformed success', 'conflict'] as const) {
  test(`bulk upload handles ${outcome} without retrying another endpoint`, async ({ page }) => {
    let requests = 0;
    let createdId: number | undefined;
    const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
    const headers = { Authorization: `Bearer ${(await login.json()).token}` };
    const title = `Unconfirmed Album ${outcome}`;
    page.on('request', request => {
      if (/\/api\/(bulk|music\/bulk)/.test(new URL(request.url()).pathname)) requests += 1;
    });
    await page.route('**/api/bulk/music', async route => {
      if (outcome === 'lost response') {
        const created = await page.request.post('/api/media', {
          headers,
          data: { title, artist: 'Test Artist', category: 'Music', genre: '', price_data_json: '{}' },
        });
        expect(created.ok()).toBeTruthy();
        createdId = (await created.json()).id;
        await route.abort();
      } else if (outcome === 'server error') {
        await route.fulfill({ status: 500, json: { detail: 'Server error' } });
      } else if (outcome === 'malformed success') {
        await route.fulfill({ json: { results: [{ line: `${title} - Test Artist`, status: 'success' }] } });
      } else {
        await route.fulfill({ status: 409, json: { detail: 'Conflict' } });
      }
    });

    try {
      await page.goto('/');
      await page.locator('.boot-screen').press('Space');
      await page.getByRole('button', { name: 'Music', exact: true }).click();
      await page.locator('.admin-launch').click();
      await page.locator('#admin-password').fill('test-admin-password');
      await page.getByRole('button', { name: 'Log In' }).click();
      await page.locator('.admin-hub-card', { hasText: 'Library Manager' }).click();
      await page.locator('.admin-tabs').first().getByRole('button', { name: 'Music', exact: true }).click();
      await page.getByRole('button', { name: /Bulk Upload/ }).click();
      await page.locator('.bulk-upload-textarea').fill(`${title} - Test Artist`);
      await page.getByRole('button', { name: 'Upload Albums' }).click();
      const result = page.locator('.bulk-result-item');
      if (outcome === 'conflict') {
        await expect(result).toContainText('Conflict');
      } else {
        await expect(result).toContainText('Result unconfirmed');
        await expect(page.locator('.bulk-progress-error')).toContainText('Check the library before retrying');
      }
      expect(requests).toBe(1);
      if (outcome === 'lost response') {
        expect(createdId).toBeDefined();
        expect((await page.request.get(`/api/media/${createdId}`)).ok()).toBeTruthy();
      }
    } finally {
      if (createdId) await page.request.delete(`/api/media/${createdId}`, { headers });
    }
  });
}

test('ambiguous bulk upload remains retryable and updates after selecting a match', async ({ page }) => {
  const login = await page.request.post('/api/admin/login', { data: { password: 'test-admin-password' } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  const title = 'Reviewable Album';
  const created = await page.request.post('/api/media', {
    headers,
    data: { title, artist: 'Test Artist', category: 'Music', genre: '', price_data_json: '{}' },
  });
  expect(created.ok()).toBeTruthy();
  const id = (await created.json()).id;
  let attempts = 0;
  await page.route('**/api/bulk/music', route => route.fulfill({
    json: { results: [{
      line: `${title} - Test Artist`, status: 'needs_review', id, title,
      error: 'Ambiguous match', candidates: [{ title: 'Selected Album', artist: 'Test Artist', album_id: 42 }],
    }] },
  }));
  await page.route(`**/api/fetch-tools/music/${id}`, async route => {
    expect(route.request().postDataJSON().album_id).toBe(42);
    attempts += 1;
    await route.fulfill(attempts === 1
      ? { status: 502, json: { detail: 'Lookup failed' } }
      : { json: { status: 'success' } });
  });

  try {
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-hub-card', { hasText: 'Library Manager' }).click();
    await page.locator('.admin-tabs').first().getByRole('button', { name: 'Music', exact: true }).click();
    await page.getByRole('button', { name: /Bulk Upload/ }).click();
    await page.locator('.bulk-upload-textarea').fill(`${title} - Test Artist`);
    await page.getByRole('button', { name: 'Upload Albums' }).click();
    const result = page.locator('.bulk-result-item');
    const candidate = result.getByRole('button', { name: /Selected Album/ });
    await expect(candidate).toBeEnabled();
    await candidate.click();
    await expect(result).toContainText('Lookup failed');
    await expect(candidate).toBeEnabled();
    await candidate.click();
    await expect(result).toContainText('Added: Selected Album');
    await expect(candidate).toHaveCount(0);
    await expect(page.locator('.bulk-progress-text')).toContainText('1 succeeded');
    await expect(page.locator('.bulk-progress-panel')).not.toContainText('need review');
    expect(attempts).toBe(2);
  } finally {
    await page.request.delete(`/api/media/${id}`, { headers });
  }
});

test('changing sections during bulk upload preserves its destination and review source', async ({ page }) => {
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  const requests: unknown[] = [];
  await page.route('**/api/bulk/music', async route => {
    const body = route.request().postDataJSON();
    requests.push(body);
    if (requests.length === 1) await gate;
    const line = body.items[0];
    await route.fulfill({ json: { results: [line.startsWith('First')
      ? { line, status: 'needs_review', id: 501, title: 'First', candidates: [{ title: 'Match', album_id: 42 }] }
      : { line, status: 'success', id: 502, title: 'Second' }] } });
  });
  let reviewRequests = 0;
  await page.route('**/api/fetch-tools/music/501', route => {
    reviewRequests += 1;
    return route.fulfill({ json: { id: 501, changed: true } });
  });

  try {
    await page.goto('/');
    await page.locator('.boot-screen').press('Space');
    await page.getByRole('button', { name: 'Music', exact: true }).click();
    await page.locator('.admin-launch').click();
    await page.locator('#admin-password').fill('test-admin-password');
    await page.getByRole('button', { name: 'Log In' }).click();
    await page.locator('.admin-hub-card', { hasText: 'Library Manager' }).click();
    await page.locator('.admin-tabs').first().getByRole('button', { name: 'Music', exact: true }).click();
    const toggle = page.getByRole('button', { name: /Bulk Upload/ });
    await toggle.click();
    await page.locator('.bulk-upload-textarea').fill('First - Artist\nSecond - Artist');
    await page.getByRole('button', { name: 'Upload Albums' }).click();
    await expect.poll(() => requests.length).toBe(1);
    await expect(toggle).toBeDisabled();
    await page.locator('.admin-tabs').first().getByRole('button', { name: 'Games', exact: true }).click();
    release();
    await expect(page.locator('.bulk-progress-text')).toContainText('Processed 2/2');
    await expect(page.locator('.bulk-progress-panel')).toContainText('Upload: Music library');
    expect(requests).toEqual([{ items: ['First - Artist'] }, { items: ['Second - Artist'] }]);
    await page.locator('.bulk-result-item', { hasText: 'First' }).getByRole('button', { name: /Match/ }).click();
    await expect(page.locator('.bulk-result-item', { hasText: 'First' })).toContainText('Added: Match');
    expect(reviewRequests).toBe(1);
  } finally {
    release();
  }
});
