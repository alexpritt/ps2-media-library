// Which price applies to the owned copy. Mirrors backend/price_editions.py.
import type { MediaItem } from './types';

export type Edition = 'loose' | 'cib' | 'new' | 'standard' | 'limited' | 'repress';
export type PriceData = Record<string, unknown>;
export type EditionItem = Pick<MediaItem, 'category' | 'title' | 'tags' | 'owned_edition' | 'price_data_json'>;

export const EDITIONS: Record<'Games' | 'Music', { id: Edition; label: string }[]> = {
  Games: [{ id: 'loose', label: 'Loose' }, { id: 'cib', label: 'CIB' }, { id: 'new', label: 'Sealed' }],
  Music: [{ id: 'standard', label: 'Standard' }, { id: 'limited', label: 'Limited' }, { id: 'repress', label: 'Repress' }],
};

export function editionsFor(category: string) {
  return category === 'Games' || category === 'Music' ? EDITIONS[category] : [];
}

export function editionLabel(category: string, edition: Edition | null) {
  return editionsFor(category).find((entry) => entry.id === edition)?.label ?? '';
}

function record(value: unknown): PriceData {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as PriceData : {};
}

export function parsePriceData(raw: string | null | undefined): PriceData {
  if (!raw) return {};
  try {
    return record(JSON.parse(raw));
  } catch {
    return {};
  }
}

const finite = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? value : null;

export function manualValue(data: PriceData, edition: Edition): number | null {
  const value = finite(record(data.manual)[edition]);
  return value !== null && value >= 0 ? value : null;
}

export function editionValue(data: PriceData, edition: Edition): number | null {
  return manualValue(data, edition) ?? finite(record(record(data.average)[edition]).value);
}

export function effectiveEdition(item: Omit<EditionItem, 'price_data_json'>, data: PriceData): Edition | null {
  const editions = editionsFor(item.category).map((entry) => entry.id);
  if (!editions.length) return null;
  const owned = item.owned_edition as Edition;
  if (editions.includes(owned)) return owned;
  const text = `${item.title ?? ''} ${item.tags ?? ''}`.toLowerCase();
  const tags = (item.tags ?? '').toLowerCase().split(',').map((tag) => tag.trim());
  if (item.category === 'Games') {
    if (/\bdisc[ -]only\b|\[loose\]/.test(text) || tags.includes('loose')) return 'loose';
    if (/\[sealed\]|\bfactory sealed\b/.test(text) || tags.includes('sealed')) return 'new';
    return 'cib';
  }
  if (/\blimited\b|\brsd\b|record store day/.test(text)) return 'limited';
  if (/\brepress\b|\breissue\b/.test(text)) return 'repress';
  if (editions.includes(data.matched_edition as Edition)) return data.matched_edition as Edition;
  const priced = editions.filter((edition) => editionValue(data, edition) !== null);
  return priced.length === 1 ? priced[0] : 'standard';
}

/** Settings saved next to the prices. A missing key is left as it was. */
export type PriceSettings = { barcode?: string; target?: number | null };

export function targetPrice(data: PriceData): number | null {
  const value = finite(data.target);
  return value !== null && value > 0 ? value : null;
}

/** True when the edition being priced has dropped to the wish-list target. */
export function targetReached(item: EditionItem): boolean {
  const data = parsePriceData(item.price_data_json);
  const target = targetPrice(data);
  const edition = effectiveEdition(item, data);
  const value = edition ? editionValue(data, edition) : null;
  return target !== null && value !== null && value <= target;
}

export const barcodeDigits = (value: string) => value.replace(/[ -]/g, '');

/** Replaces the manually entered prices and settings; fetched values are left untouched. */
export function withManualPrices(
  raw: string | null | undefined,
  category: 'Games' | 'Music',
  manual: Partial<Record<Edition, number>>,
  forgetListing: boolean,
  settings: PriceSettings = {},
): string {
  const data = parsePriceData(raw);
  if (!data.average) {
    data.kind = category === 'Games' ? 'game' : 'music';
    data.source = 'manual';
    data.average = Object.fromEntries(EDITIONS[category].map(({ id }) => [id, { value: null, url: null }]));
  }
  if (Object.keys(manual).length) data.manual = manual;
  else delete data.manual;
  for (const [key, value] of Object.entries(settings)) {
    if (value) data[key] = value;
    else delete data[key];
  }
  if (forgetListing) {
    delete data.pinned_for;
    delete data.pinned_url;
    delete data.pinned_release_id;
  }
  return JSON.stringify(data);
}

/** Price data holding only settings, such as a barcode, still counts as having no prices. */
export function hasNoPrices(raw: string | null | undefined): boolean {
  const data = parsePriceData(raw);
  return !raw?.trim() || (data.source === 'manual' && !data.manual);
}

export function isStalePrice(fetchedAt: string | null | undefined, days: number): boolean {
  const time = fetchedAt ? Date.parse(fetchedAt) : NaN;
  return Number.isNaN(time) || Date.now() - time > days * 86_400_000;
}

export type PriceFetch = { id: 'ebay' | 'discogs' | 'pricecharting'; label: string; at: string; outOfDate: boolean };

/** When each provider's figures on screen were fetched. eBay and Discogs expect them to be under six hours old. */
export function priceFetches(raw: string | null | undefined, lastFetchedAt: string | null | undefined): PriceFetch[] {
  const data = parsePriceData(raw);
  const markets = record(data.markets);
  const labels = { ebay: 'eBay', discogs: 'Discogs', pricecharting: 'PriceCharting' } as const;
  return (Object.keys(labels) as PriceFetch['id'][]).flatMap((id) => {
    const fetched = record(markets[id]).fetched_at;
    const at = typeof fetched === 'string' ? fetched : data.source === id ? lastFetchedAt : null;
    return at ? [{ id, label: labels[id], at, outOfDate: id !== 'pricecharting' && isStalePrice(at, 0.25) }] : [];
  });
}

/** The Discogs page behind the figures; their terms require the credit to link there. */
export function discogsPageUrl(raw: string | null | undefined): string | null {
  const data = parsePriceData(raw);
  const market = record(record(data.markets).discogs);
  const entries = [...Object.values(record(market.active)), ...Object.values(record(market.suggested))];
  const candidates = [data.source === 'discogs' ? data.source_url : null, ...entries.map((entry) => record(entry).url)];
  const url = candidates.find((value) => typeof value === 'string' && value.startsWith('https://www.discogs.com/'));
  if (url) return url as string;
  return data.source === 'discogs' || Object.keys(market).length ? 'https://www.discogs.com/' : null;
}

export function withExcludedListings(raw: string | null | undefined, ids: string[]): string {
  const data = parsePriceData(raw);
  if (ids.length) data.ebay_excluded = ids;
  else delete data.ebay_excluded;
  return JSON.stringify(data);
}

export function priceSearchUrl(category: string, title: string, owner: string | null | undefined): string {
  const query = encodeURIComponent(`${title.replace(/\s*\[[^\]]*\]\s*$/, '')} ${owner ?? ''}`.trim());
  return category === 'Games'
    ? `https://www.pricecharting.com/search-products?type=prices&q=${query}`
    : `https://www.discogs.com/search/?q=${query}&type=release&format_exact=Vinyl`;
}
