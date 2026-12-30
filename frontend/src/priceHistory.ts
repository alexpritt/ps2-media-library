import type { Edition } from './priceEditions';

export type PriceSource = 'ebay' | 'discogs' | 'other';
export type PriceKind = 'asking' | 'sold' | 'suggested';
export type PricePoint = {
  id: number;
  source: PriceSource;
  kind: PriceKind;
  edition: Edition;
  value: number;
  recorded_on: string;
  origin: 'auto' | 'logged';
};

export const SOURCES: { id: PriceSource; label: string }[] = [
  { id: 'ebay', label: 'eBay' }, { id: 'discogs', label: 'Discogs' }, { id: 'other', label: 'Other' },
];

/** `market` is the key each kind is stored under in price_data_json.markets. */
export const KINDS: { id: PriceKind; label: string; market: string }[] = [
  { id: 'asking', label: 'Asking', market: 'active' },
  { id: 'sold', label: 'Sold', market: 'sold' },
  { id: 'suggested', label: 'Suggested', market: 'suggested' },
];

export function ebaySearchUrl(category: 'Games' | 'Music', title: string, owner: string, sold: boolean) {
  const name = title.replace(/\s*[[(].*?[\])]/g, '').trim() || title;
  const query = new URLSearchParams({
    _nkw: (category === 'Games' ? `${name} ${owner}` : `${owner} ${name} vinyl`).trim(),
    _sacat: category === 'Games' ? '139973' : '176985',
  });
  if (sold) {
    query.set('LH_Sold', '1');
    query.set('LH_Complete', '1');
  }
  return `https://www.ebay.com/sch/i.html?${query}`;
}
