import type { MediaItem } from './types';

type SearchableItem = Pick<MediaItem,
  'title' | 'platform' | 'genre' | 'genres' | 'publisher' | 'artist' | 'rating'
  | 'cooperative' | 'release_date' | 'notes' | 'tags' | 'year_released' | 'players'
>;

export function matchesLibrarySearch(item: SearchableItem, query: string): boolean {
  if (!query) return true;
  const tokens: string[] = [];
  const push = (...values: Array<string | number | null | undefined>) => {
    for (const value of values) {
      const text = String(value ?? '').trim();
      if (text) tokens.push(text.toLowerCase());
    }
  };

  push(item.title, item.platform, item.genre, item.genres, item.publisher, item.artist,
    item.rating, item.cooperative, item.release_date, item.notes, item.tags);
  if (item.year_released != null) push(String(item.year_released));
  if (item.players != null) {
    push(
      String(item.players),
      `${item.players} player`,
      `${item.players} players`,
      `players ${item.players}`,
      `player count ${item.players}`,
    );
  }
  return tokens.some((token) => token.includes(query));
}
