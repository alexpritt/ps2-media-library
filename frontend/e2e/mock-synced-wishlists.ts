import type { BrowserContext } from '@playwright/test';

type RecordValue = {
  wishlistId: string;
  revision: number;
  item: unknown;
};

export async function mockSyncedWishlists(context: BrowserContext) {
  const lists = new Map<string, Map<string, RecordValue>>();
  await context.route('**/api/wishlist/synced/**', async route => {
    const request = route.request();
    const [, kind] = new URL(request.url()).pathname.match(/\/synced\/(console|music)/) ?? [];
    if (!kind) {
      await route.fallback();
      return;
    }
    let entries = lists.get(kind);
    if (!entries) {
      entries = new Map();
      lists.set(kind, entries);
    }
    if (request.method() === 'GET') {
      await route.fulfill({ json: [...entries.values()] });
      return;
    }
    const change = request.postDataJSON() as { wishlistId: string; baseRevision: number; item: unknown };
    const previous = entries.get(change.wishlistId);
    if ((previous?.revision ?? 0) !== change.baseRevision) {
      await route.fulfill({ status: 409, json: { detail: previous } });
      return;
    }
    const saved = { wishlistId: change.wishlistId, revision: change.baseRevision + 1, item: change.item };
    entries.set(change.wishlistId, saved);
    await route.fulfill({ json: { status: 'applied', ...saved } });
  });
}
