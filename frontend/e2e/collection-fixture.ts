import type { Page } from '@playwright/test';
import type { MediaItem } from '../src/types';
import { collectionPrice } from '../src/collection';

export function fixtureItem(item: Partial<MediaItem> & Pick<MediaItem, 'id' | 'title' | 'category'>): MediaItem {
  return {
    platform: null, genre: '', genres: null, year_released: null, release_date: null,
    rating: null, players: null, cooperative: null, artist: null, publisher: null,
    format: null, region: null, cover_image: null, spine_image: null, disc_image: null,
    tags: null, notes: null, star_rating: null, price_data_json: null, price_last_fetched_at: null,
    ...item,
  };
}

export function fixtureIndex(item: MediaItem) {
  const { format, region, cover_image, spine_image, disc_image, price_data_json, price_last_fetched_at, ...entry } = item;
  return { ...entry, priceValue: collectionPrice(item, item.category === 'Music') };
}

export async function mockOwnedLibrary(
  page: Page,
  getItems: () => Array<Partial<MediaItem> & Pick<MediaItem, 'id' | 'title' | 'category'>>,
  onIndex?: () => void,
) {
  await page.route('**/api/collection/index?**', route => {
    onIndex?.();
    return route.fulfill({ json: getItems().map(fixtureItem).map(fixtureIndex) });
  });
  await page.route('**/api/collection/page?**', route => {
    const items = getItems().map(fixtureItem);
    const ids = new URL(route.request().url()).searchParams.getAll('ids').map(Number);
    return route.fulfill({ json: ids.map(id => items.find(item => item.id === id)) });
  });
}
