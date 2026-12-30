// Reads prices out of text the admin copied from a sold-listings page in their own browser.
// Nothing here makes a request to eBay.
import type { Edition } from './priceEditions';

export type PastedSale = { title: string; value: number; date: string; edition: Edition };

const DATE_LINE = /\bsold\s+([a-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})/i;
const PRICE_LINE = /^\$\s?([\d,]+(?:\.\d{1,2})?)(?!\s*(?:to\b|shipping|delivery))/i;
const NOISE = /^(opens in a new window.*|new listing|sponsored|pre-owned|brand new|or best offer|best offer accepted|buy it now|free .*)$/i;
const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];

export function guessEdition(category: 'Games' | 'Music', text: string): Edition | null {
  const value = text.toLowerCase().replace(/['’]/g, '');
  if (category === 'Music') {
    if (/\b(limited|colou?red|colou?r vinyl|numbered|exclusive|variant|rsd|record store day|splatter|marbled?)\b/.test(value)) return 'limited';
    return /\b(repress|reissue|remaster(ed)?)\b/.test(value) ? 'repress' : 'standard';
  }
  if (/\b(disc only|game only|cart only|cartridge only|loose)\b/.test(value)) return 'loose';
  if (/\b(no manual|missing manual|without manual|no case)\b/.test(value)) return null;
  if (/\b(sealed|brand new)\b/.test(value)) return 'new';
  return /\b(cib|complete|manual)\b/.test(value) ? 'cib' : null;
}

/**
 * With "Sold <date>" lines, the first price after each one is that sale. Without them,
 * every price line counts and is dated today.
 */
export function parsePastedSales(
  text: string, category: 'Games' | 'Music', today: string, fallback: Edition,
): { sales: PastedSale[]; tooOld: number } {
  const lines = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const dated = lines.some((line) => DATE_LINE.test(line));
  const oldest = new Date(Date.parse(today) - 365 * 86_400_000).toISOString().slice(0, 10);
  const sales: PastedSale[] = [];
  let tooOld = 0;
  let date = dated ? '' : today;
  let context: string[] = [];

  for (const line of lines) {
    const sold = line.match(DATE_LINE);
    if (sold) {
      const month = MONTHS.indexOf(sold[1].toLowerCase()) + 1;
      date = month ? `${sold[3]}-${String(month).padStart(2, '0')}-${sold[2].padStart(2, '0')}` : '';
      context = [];
      continue;
    }
    const price = line.match(PRICE_LINE);
    if (!price) {
      context.push(line);
      continue;
    }
    const value = Number(price[1].replace(/,/g, ''));
    if (date && value > 0 && value <= 1_000_000) {
      if (date < oldest) {
        tooOld += 1;
      } else {
        const title = context.find((entry) => entry.length > 8 && !NOISE.test(entry)) ?? '';
        sales.push({
          title: title.replace(/opens in a new window.*$/i, ''),
          value,
          date: date > today ? today : date,
          edition: guessEdition(category, context.join(' ')) ?? fallback,
        });
      }
    }
    if (dated) date = '';
    context = [];
  }
  return { sales: sales.slice(0, 100), tooOld };
}

export function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  const value = sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
  return Math.round(value * 100) / 100;
}
