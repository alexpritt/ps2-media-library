import type { MediaItem } from './types';

export type GameArtField = 'cover_image' | 'spine_image' | 'disc_image';
type ApiPath = (path: string) => string;

export type CollectionOverview = {
  totalGames: number;
  cibTotal: number;
  platformCounts: { platform: string | null; count: number }[];
};

export function isCollectionOverview(value: unknown): value is CollectionOverview {
  if (!value || typeof value !== 'object' || !('totalGames' in value) || typeof value.totalGames !== 'number'
    || !Number.isSafeInteger(value.totalGames) || value.totalGames < 0
    || !('cibTotal' in value) || typeof value.cibTotal !== 'number' || !Number.isFinite(value.cibTotal)
    || !('platformCounts' in value) || !Array.isArray(value.platformCounts)) return false;
  const seen = new Set<string | null>();
  let total = 0;
  for (const entry of value.platformCounts) {
    if (!entry || typeof entry !== 'object' || !('platform' in entry)
      || (entry.platform !== null && typeof entry.platform !== 'string')
      || !('count' in entry) || typeof entry.count !== 'number'
      || !Number.isSafeInteger(entry.count) || entry.count < 1 || seen.has(entry.platform)) return false;
    seen.add(entry.platform);
    total += entry.count;
  }
  return total === value.totalGames;
}

const mediaArtworkFields: GameArtField[] = ['cover_image', 'spine_image', 'disc_image'];

function artworkReference(itemId: number, field: GameArtField) {
  return `/api/media/${itemId}/artwork/${field}`;
}

export function mediaWithArtworkUrls(items: MediaItem[], apiPath: ApiPath): MediaItem[] {
  return items.map((item) => {
    const result = { ...item };
    for (const field of mediaArtworkFields) {
      if (result[field] === artworkReference(item.id, field)) result[field] = apiPath(result[field]);
    }
    return result;
  });
}

export function omitUnchangedArtwork(
  payload: Partial<Pick<MediaItem, GameArtField>>,
  original: MediaItem,
  apiPath: ApiPath,
) {
  for (const field of mediaArtworkFields) {
    if (payload[field] === apiPath(artworkReference(original.id, field))
      && payload[field] === original[field]) delete payload[field];
  }
}

export function isCollectionItem(value: unknown): value is MediaItem {
  if (!value || typeof value !== 'object') return false;
  const item = value as Record<string, unknown>;
  const nullableString = (entry: unknown) => entry === null || typeof entry === 'string';
  const nullableNumber = (entry: unknown) => entry === null || typeof entry === 'number';
  return typeof item.id === 'number' && Number.isSafeInteger(item.id) && item.id > 0
    && typeof item.title === 'string' && typeof item.category === 'string' && typeof item.genre === 'string'
    && ['platform', 'genres', 'release_date', 'rating', 'cooperative', 'artist', 'publisher', 'format',
      'region', 'cover_image', 'spine_image', 'disc_image', 'tags', 'notes'].every((key) => nullableString(item[key]))
    && ['year_released', 'players', 'star_rating'].every((key) => nullableNumber(item[key]))
    && (item.price_data_json === undefined || nullableString(item.price_data_json))
    && (item.price_last_fetched_at === undefined || nullableString(item.price_last_fetched_at));
}

export async function fetchCollection(
  params: URLSearchParams,
  isCurrent: () => boolean,
  apiPath: ApiPath,
  signal: AbortSignal,
): Promise<MediaItem[] | null> {
  const items: MediaItem[] = [];
  let after: number | null = null;
  let through: number | null = null;
  do {
    const pageParams = new URLSearchParams(params);
    if (after !== null && through !== null) {
      pageParams.set('after_id', String(after));
      pageParams.set('through_id', String(through));
    }
    const query = pageParams.toString();
    const response = await fetch(apiPath(`/api/media${query ? `?${query}` : ''}`), {
      headers: { Prefer: 'collection=paged, artwork=references' },
      signal,
    });
    if (!response.ok) throw new Error(`Collection request failed (${response.status}).`);
    const data: unknown = await response.json();
    if (!isCurrent()) return null;
    if (Array.isArray(data)) {
      if (after !== null) throw new Error('The server stopped returning collection pages.');
      return data as MediaItem[];
    }
    if (!data || typeof data !== 'object' || !('items' in data) || !Array.isArray(data.items)
      || !('nextAfter' in data) || !('throughId' in data)
      || (data.throughId !== null && (typeof data.throughId !== 'number'
        || !Number.isSafeInteger(data.throughId) || data.throughId < 1))
      || (data.nextAfter !== null && (typeof data.nextAfter !== 'number'
        || !Number.isSafeInteger(data.nextAfter) || data.nextAfter < 1))
      || (after !== null && data.throughId !== through)
      || data.items.length > 100) {
      throw new Error('Invalid collection page.');
    }
    const page: MediaItem[] = [];
    let previous: number = after ?? 0;
    for (const entry of data.items) {
      if (!isCollectionItem(entry) || entry.id <= previous || data.throughId === null || entry.id > data.throughId) {
        throw new Error('Invalid collection item or page order.');
      }
      page.push(entry);
      previous = entry.id;
    }
    if (data.nextAfter !== null && (data.items.length !== 100 || data.nextAfter !== previous
      || data.throughId === null || data.nextAfter >= data.throughId)) {
      throw new Error('Invalid collection page cursor.');
    }
    items.push(...page);
    after = data.nextAfter;
    through = data.throughId;
  } while (after !== null);
  return items;
}
