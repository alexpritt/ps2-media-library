import { test, expect } from '@playwright/test';
import { mockOwnedLibrary } from './collection-fixture';

for (const returning of [false, true]) {
  test(`${returning ? 'returning' : 'first-time'} visitors start boot video at the correct time`, async ({ page }) => {
    let releaseVideo = () => {};
    const gate = new Promise<void>(resolve => { releaseVideo = resolve; });
    await page.route('**/ps2-intro.mov', async route => {
      await gate;
      await route.abort();
    });
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.addInitScript((isReturning) => {
      if (isReturning) localStorage.setItem('ps2-boot-visited', 'true');
      const positions = new WeakMap<HTMLMediaElement, number>();
      const plays: number[] = [];
      (window as Window & { bootTestPlays: number[] }).bootTestPlays = plays;
      Object.defineProperty(HTMLMediaElement.prototype, 'readyState', { configurable: true, get: () => 4 });
      Object.defineProperty(HTMLMediaElement.prototype, 'currentTime', {
        configurable: true,
        get() { return positions.get(this) ?? 0; },
        set(value: number) { positions.set(this, value); },
      });
      HTMLMediaElement.prototype.play = function () {
        plays.push(this.currentTime);
        setTimeout(() => this.dispatchEvent(new Event('timeupdate')), 0);
        return Promise.resolve();
      };
    }, returning);
    try {
      await page.goto('/', { waitUntil: 'domcontentloaded' });
      const plays = () => page.evaluate(() => (window as Window & { bootTestPlays: number[] }).bootTestPlays);
      await expect.poll(plays).not.toEqual([]);
      expect((await plays())[0]).toBe(returning ? 6 : 0);
      await expect(page.locator('.boot-video')).toHaveAttribute('src', /ps2-intro/);
      await expect(page.locator('.boot-os-backdrop')).toHaveCount(0);
      if (!returning) {
        await expect(page.getByRole('button', { name: 'Games', exact: true })).toHaveCount(0);
        await page.locator('.boot-video').evaluate((video: HTMLVideoElement) => {
          video.currentTime = 9;
          video.dispatchEvent(new Event('timeupdate'));
        });
        await expect(page.getByRole('button', { name: 'Games', exact: true })).toBeVisible();
        await page.reload({ waitUntil: 'domcontentloaded' });
        await expect.poll(plays).not.toEqual([]);
        expect((await plays())[0]).toBe(6);
      }
      await expect(page.getByRole('button', { name: 'Music', exact: true })).toBeVisible();
      await page.getByRole('button', { name: 'Music', exact: true }).click();
      await expect(page.locator('.library-screen')).toBeVisible();
      await page.goBack({ waitUntil: 'domcontentloaded' });
      await expect.poll(async () => (await plays()).slice(-1)[0]).toBe(6);
      await expect(page.getByRole('button', { name: 'Games', exact: true })).toBeVisible();
    } finally {
      releaseVideo();
    }
  });
}

test('rapid boot selections only navigate to the first choice', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await expect(page.getByRole('button', { name: 'Games', exact: true })).toBeVisible();
  await page.evaluate(() => {
    const buttons = document.querySelectorAll<HTMLButtonElement>('.boot-option');
    buttons[0].click();
    buttons[1].click();
  });
  await expect(page.locator('.console-screen')).toBeVisible();
  await expect(page.locator('.ps2-screen.transitioning')).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => history.state.category)).toBe('Games');
  await expect(page.locator('.library-screen')).toHaveCount(0);
});

test('browser back cancels an in-flight screen transition', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await expect(page.locator('.console-screen')).toBeVisible();
  await expect(page.locator('.ps2-screen.transitioning')).toHaveCount(0);
  // Go back in the same task so a slow runner cannot finish the transition first.
  await page.getByRole('button', { name: 'Select PlayStation 2' }).evaluate((button: HTMLButtonElement) => {
    button.click();
    history.back();
  });
  await expect(page.locator('.boot-screen')).toBeVisible();
  await page.waitForTimeout(900);
  await expect.poll(() => page.evaluate(() => history.state.stage)).toBe('boot');
  await expect(page.locator('.library-screen')).toHaveCount(0);
});

test('the incoming screen accepts a selection while its transition finishes', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.goto('/');
  await page.locator('.boot-screen').press('Space');
  await page.getByRole('button', { name: 'Games', exact: true }).click();
  await expect(page.locator('.console-screen')).toBeVisible();
  await expect(page.locator('.ps2-screen.transitioning')).toHaveCount(1);
  await page.getByRole('button', { name: 'Select PlayStation 2' }).evaluate((button: HTMLButtonElement) => button.click());
  await expect(page.locator('.library-screen')).toBeVisible();
  await expect.poll(() => page.evaluate(() => history.state.console)).toBe('PlayStation 2');
});

for (const width of [1280, 390]) {
  test(`library drag pagination preserves bounds, clicks and history at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    const items = Array.from({ length: 16 }, (_, index) => ({
      id: 10000 + index, title: `Gesture Game ${String(index).padStart(2, '0')}`,
      category: 'Games', platform: 'PlayStation 2', genre: 'Action',
    }));
    let libraryLoads = 0;
    await mockOwnedLibrary(page, () => items, () => { libraryLoads += 1; });
    await page.goto('/');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.getByRole('button', { name: 'Select PlayStation 2' }).click();
    const grid = page.locator('.library-grid');
    const drag = async (direction: number) => {
      const box = await grid.locator('.library-card').nth(3).boundingBox();
      expect(box).not.toBeNull();
      if (!box) throw new Error('Card is not visible');
      const x = box.x + box.width / 2;
      const y = box.y + box.height / 2;
      await page.mouse.move(x, y);
      await page.mouse.down();
      await page.mouse.move(x + direction * (width > 420 ? 180 : 100), y, { steps: 8 });
      await page.mouse.up();
    };
    await expect(grid.locator('.library-card').first()).toBeVisible();
    await drag(1);
    await expect.poll(() => page.evaluate(() => history.state.page)).toBe(0);
    await expect(page.locator('.details-screen')).toHaveCount(0);
    await drag(-1);
    await expect.poll(() => page.evaluate(() => history.state.page)).toBe(1);
    await expect(page.locator('.details-screen')).toHaveCount(0);
    await grid.dispatchEvent('pointerdown', { isPrimary: true, button: 0, pointerId: 7, pointerType: 'touch', clientX: 100, clientY: 100 });
    await grid.dispatchEvent('pointermove', { pointerId: 7, pointerType: 'touch', clientX: 105, clientY: 180 });
    await grid.dispatchEvent('pointerup', { pointerId: 7, pointerType: 'touch', clientX: 105, clientY: 180 });
    await expect.poll(() => page.evaluate(() => history.state.page)).toBe(1);
    await page.locator('.library-screen').getByRole('button', { name: 'Previous page' }).click();
    await expect.poll(() => page.evaluate(() => history.state.page)).toBe(0);
    const loadsBeforeHistory = libraryLoads;
    await page.goBack();
    await expect.poll(() => page.evaluate(() => history.state.page)).toBe(1);
    await expect(grid).toHaveCSS('--page-direction', '1');
    await page.goBack();
    await expect.poll(() => page.evaluate(() => history.state.page)).toBe(0);
    await expect(grid).toHaveCSS('--page-direction', '-1');
    expect(libraryLoads).toBe(loadsBeforeHistory);
    await page.locator('.library-search-toggle').click();
    await page.getByPlaceholder('Search title, genre, year...').fill('Gesture Game');
    await expect(grid).toHaveCSS('--page-direction', '0');
    await expect(grid.locator('.library-card').first()).toBeVisible();
    await grid.locator('.library-card').first().click();
    await expect(page.locator('.details-screen')).toBeVisible();
  });
}

test('browser history retains the selected music wish-list page', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const items = Array.from({ length: 40 }, (_, index) => ({
    id: -index - 1, wishlistId: `history-${index}`, wishlistKind: 'music',
    title: `History Album ${index}`, category: 'Music', artist: 'Artist', genre: 'Rock',
  }));
  await page.addInitScript(items => localStorage.setItem('ps2-music-wishlist', JSON.stringify(items)), items);
  await page.goto('/');
  await page.getByRole('button', { name: 'Music', exact: true }).click();
  await page.getByRole('button', { name: 'Show Music Wish List' }).click();
  const library = page.locator('.library-screen');
  await library.getByRole('button', { name: 'Next page' }).click();
  await library.getByRole('button', { name: 'Next page' }).click();
  await expect.poll(() => page.evaluate(() => history.state.page)).toBe(2);
  await page.goBack();
  await expect.poll(() => page.evaluate(() => history.state.page)).toBe(1);
  await expect(library.locator('.library-grid')).toHaveCSS('--page-direction', '-1');
  await expect(library.locator('.library-card').first()).toBeVisible();
});

test.describe('native touch pagination', () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 900 } });
  test('swipes turn pages, cancellation and vertical gestures do not open items', async ({ page, browserName }) => {
    test.skip(browserName !== 'chromium', 'Chrome DevTools Protocol supplies native touch input.');
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await mockOwnedLibrary(page, () => Array.from({ length: 10 }, (_, index) => ({
      id: 20000 + index, title: `Touch Game ${index}`, category: 'Games',
      platform: 'PlayStation 2', genre: 'Action',
    })));
    await page.goto('/');
    await page.getByRole('button', { name: 'Games', exact: true }).click();
    await page.getByRole('button', { name: 'Select PlayStation 2' }).click();
    const card = page.locator('.library-card').nth(1);
    await expect(card).toBeVisible();
    const box = await card.boundingBox();
    if (!box) throw new Error('Card is not visible');
    const x = box.x + box.width / 2;
    const y = box.y + box.height / 2;
    const cdp = await page.context().newCDPSession(page);
    const touch = async (type: 'touchStart' | 'touchMove' | 'touchEnd' | 'touchCancel', px?: number, py?: number) => {
      await cdp.send('Input.dispatchTouchEvent', {
        type, touchPoints: px == null || py == null ? [] : [{ x: px, y: py, id: 1 }],
      });
    };
    await touch('touchStart', x, y);
    await touch('touchMove', x + 100, y);
    await touch('touchEnd');
    await expect.poll(() => page.evaluate(() => history.state.page)).toBe(0);
    await touch('touchStart', x, y);
    await touch('touchMove', x - 100, y);
    await touch('touchEnd');
    await expect.poll(() => page.evaluate(() => history.state.page)).toBe(1);
    await expect(page.locator('.details-screen')).toHaveCount(0);
    const library = page.locator('.library-screen');
    const totalPages = Number((await library.locator('.pager-info').innerText()).split('/')[1].trim());
    for (let current = 1; current < totalPages - 1; current += 1) {
      await library.getByRole('button', { name: 'Next page' }).click();
    }
    const lastPage = totalPages - 1;
    await expect.poll(() => page.evaluate(() => history.state.page)).toBe(lastPage);
    await touch('touchStart', x, y);
    await touch('touchMove', x - 100, y);
    await touch('touchEnd');
    await expect.poll(() => page.evaluate(() => history.state.page)).toBe(lastPage);
    await touch('touchStart', x, y);
    await touch('touchMove', x + 100, y);
    await touch('touchCancel');
    await expect.poll(() => page.evaluate(() => history.state.page)).toBe(lastPage);
    await touch('touchStart', x, y);
    await touch('touchMove', x + 5, y + 100);
    await touch('touchEnd');
    await expect.poll(() => page.evaluate(() => history.state.page)).toBe(lastPage);
    await expect(page.locator('.details-screen')).toHaveCount(0);
    await cdp.detach();
  });
});

test('unsupported boot video falls back to usable library choices', async ({ page }) => {
  await page.route('**/ps2-intro*', route => route.abort());
  await page.goto('/');
  await page.locator('.boot-video').dispatchEvent('error', { bubbles: false });
  await expect(page.getByRole('button', { name: 'Games', exact: true })).toBeVisible();
  await expect(page.locator('.boot-os-backdrop')).toHaveCount(0);
  await page.getByRole('button', { name: 'Music', exact: true }).click();
  await expect(page.locator('.library-screen')).toBeVisible();
});

test('reduced motion skips video and vinyl pops horizontally on keyboard focus', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await mockOwnedLibrary(page, () => [
    { id: 10000, title: 'Focused Vinyl', category: 'Music', genre: 'Rock', artist: 'Test Artist' },
  ]);
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'Music', exact: true })).toBeVisible();
  await expect(page.locator('.boot-video')).toHaveJSProperty('paused', true);
  await page.getByRole('button', { name: 'Music', exact: true }).click();
  const card = page.getByRole('button', { name: 'Open Focused Vinyl' });
  await expect(card).toBeVisible();
  const record = card.locator('.vinyl-record');
  await expect(card).toHaveCSS('transform', 'none');
  await page.mouse.move(0, 0);
  const before = await record.boundingBox();
  await page.keyboard.press('Tab');
  await card.focus();
  await expect.poll(async () => {
    const after = await record.boundingBox();
    return after && before ? Math.round(after.x - before.x) : null;
  }).toBe(12);
  const after = await record.boundingBox();
  expect(after?.y).toBe(before?.y);
  await expect(card).toHaveCSS('animation-delay', '0s');
});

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
    const overviewResponse = page.waitForResponse('**/api/collection/overview');
    await page.goto('/', { waitUntil: 'domcontentloaded' });
    await expect.poll(() => systemsRequested).toBe(true);
    await overviewResponse;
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
  const overviewFailure = page.waitForEvent('requestfailed', {
    predicate: request => request.url().endsWith('/api/collection/overview'),
  });

  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await overviewFailure;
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
