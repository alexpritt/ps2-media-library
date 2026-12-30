<script lang="ts">
  import EbayListings from './EbayListings.svelte';
  import PasteSoldPrices from './PasteSoldPrices.svelte';
  import { editionLabel, editionsFor, manualValue, parsePriceData, withManualPrices, type Edition } from './priceEditions';
  import PriceHistoryChart from './PriceHistoryChart.svelte';
  import { median, type PastedSale } from './soldPaste';
  import { KINDS, SOURCES, ebaySearchUrl, type PricePoint, type PriceSource } from './priceHistory';

  export let subject: string;
  export let category: 'Games' | 'Music';
  export let title: string;
  export let owner: string;
  export let priceDataJson: string | null | undefined;
  export let ownedEdition: Edition | null;
  export let fetchedAt: string | null | undefined;
  export let apiPath: (path: string) => string;
  export let token: string;
  export let isAdmin: boolean;
  export let onSaveData: (priceDataJson: string) => Promise<boolean>;
  export let onRefresh: () => Promise<void>;

  let points: PricePoint[] = [];
  let visible = false;
  let error = '';
  let saving = false;
  let tab: PriceSource | null = null;
  let editionFilter = '';
  let kindFilter = '';
  let rangeDays = 0;
  let logValue = '';
  let logDate = today();
  let logEdition = '';
  let logKind: 'sold' | 'asking' = 'sold';
  let request = 0;

  function today() {
    const now = new Date();
    return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
  }

  $: data = parsePriceData(priceDataJson);
  $: markets = (data.markets ?? {}) as Partial<Record<PriceSource, Record<string, unknown>>>;
  $: tabs = SOURCES.filter(({ id }) => id === 'ebay'
    || (id === 'discogs' && category === 'Music')
    || (id === 'other' && points.some((point) => point.source === 'other')));
  $: activeTab = tabs.some(({ id }) => id === tab)
    ? tab as PriceSource
    : category === 'Music' && markets.discogs ? 'discogs' : 'ebay';
  $: market = markets[activeTab];
  $: marketRows = editionsFor(category).map((edition) => ({
    ...edition,
    figures: KINDS.map((kind) => ({ ...kind, entry: figure(market, kind.market, edition.id) })),
  }));
  $: marketKinds = KINDS.filter((kind) => marketRows.some((row) => row.figures.some((f) => f.id === kind.id && f.entry)));
  $: asOf = typeof market?.fetched_at === 'string' ? new Date(market.fetched_at) : null;
  $: cutoff = rangeDays ? new Date(Date.now() - rangeDays * 86_400_000).toISOString().slice(0, 10) : '';
  $: tabPoints = points.filter((point) => point.source === activeTab);
  $: shown = tabPoints.filter((point) => (!editionFilter || point.edition === editionFilter)
    && (!kindFilter || point.kind === kindFilter) && point.recorded_on >= cutoff);
  $: soldUrl = link(markets.ebay?.sold_url) ?? ebaySearchUrl(category, title, owner, true);
  $: activeUrl = link(markets.ebay?.search_url) ?? ebaySearchUrl(category, title, owner, false);

  $: void load(subject, fetchedAt, token);

  function link(value: unknown) {
    return typeof value === 'string' && value.startsWith('https://') ? value : null;
  }

  function figure(source: Record<string, unknown> | undefined, key: string, edition: Edition) {
    const entry = (source?.[key] as Record<string, { value?: unknown; count?: unknown; low?: unknown }> | undefined)?.[edition];
    if (typeof entry?.value !== 'number') return null;
    return {
      value: entry.value,
      detail: typeof entry.count === 'number' && typeof entry.low === 'number'
        ? `${entry.count} listing${entry.count === 1 ? '' : 's'}, from $${entry.low.toFixed(2)}` : '',
    };
  }

  function headers(): Record<string, string> {
    return token ? { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' } : {};
  }

  async function load(current: string, _fetchedAt: unknown, _token: string) {
    const id = ++request;
    error = '';
    try {
      const response = await fetch(apiPath(`/api/price-history?subject=${encodeURIComponent(current)}`), { headers: headers() });
      const payload = response.ok ? await response.json() : null;
      if (id !== request) return;
      visible = Array.isArray(payload);
      points = visible ? payload : [];
      if (!visible && isAdmin) error = 'Price history is unavailable.';
    } catch {
      if (id !== request) return;
      points = [];
      visible = false;
      if (isAdmin) error = 'Price history is unavailable.';
    }
  }

  async function send(path: string, init: RequestInit) {
    saving = true;
    error = '';
    try {
      const response = await fetch(apiPath(path), { ...init, headers: headers() });
      if (!response.ok) {
        const payload = await response.json().catch(() => null);
        error = response.status === 401 ? 'Session expired. Log in again.'
          : typeof payload?.detail === 'string' ? payload.detail : 'Could not save the price.';
        return false;
      }
      await load(subject, fetchedAt, token);
      return true;
    } catch {
      error = 'Could not save the price.';
      return false;
    } finally {
      saving = false;
    }
  }

  async function logPrice() {
    const value = Number(logValue.trim().replace(/[$,]/g, ''));
    if (!logValue.trim() || !Number.isFinite(value) || value <= 0) {
      error = 'Enter the price as a number above zero.';
      return;
    }
    const edition = logEdition || ownedEdition || editionsFor(category)[0].id;
    const saved = await send('/api/price-history', {
      method: 'POST',
      body: JSON.stringify({ subject, source: activeTab, kind: logKind, edition, value, recorded_on: logDate }),
    });
    if (saved) logValue = '';
  }

  async function savePasted(sales: PastedSale[], useAsMine: boolean) {
    const editions = [...new Set(sales.map((sale) => sale.edition))];
    for (const edition of editions) {
      const points = sales.filter((sale) => sale.edition === edition).map((sale) => ({ value: sale.value, recorded_on: sale.date }));
      const saved = await send('/api/price-history/batch', {
        method: 'POST',
        body: JSON.stringify({ subject, source: 'ebay', kind: 'sold', edition, points }),
      });
      if (!saved) return false;
    }
    if (useAsMine) {
      const manual: Partial<Record<Edition, number>> = {};
      for (const { id } of editionsFor(category)) {
        const values = sales.filter((sale) => sale.edition === id).map((sale) => sale.value);
        const value = values.length ? median(values) : manualValue(data, id);
        if (value !== null) manual[id] = value;
      }
      if (!await onSaveData(withManualPrices(priceDataJson, category, manual, false))) {
        error = 'The sales were logged, but your price could not be saved.';
        return false;
      }
    }
    return true;
  }
</script>

{#if visible || error || Object.keys(markets).length}
  <div class="price-history">
    <div class="price-history-tabs" role="tablist" aria-label="Price source">
      {#each tabs as source}
        <button
          type="button"
          role="tab"
          id="price-tab-{source.id}"
          aria-selected={activeTab === source.id}
          aria-controls="price-history-panel"
          class:is-active={activeTab === source.id}
          on:click={() => (tab = source.id)}
        >{source.label}</button>
      {/each}
    </div>

    <div id="price-history-panel" role="tabpanel" aria-labelledby="price-tab-{activeTab}" class="price-history-panel">
      {#if marketKinds.length}
        <table class="price-history-market">
          <thead>
            <tr>
              <th scope="col">Edition</th>
              {#each marketKinds as kind}<th scope="col">{kind.label}</th>{/each}
            </tr>
          </thead>
          <tbody>
            {#each marketRows as row}
              <tr class:is-owned={row.id === ownedEdition}>
                <th scope="row" class="price-color--{row.id}">{row.label}</th>
                {#each row.figures.filter((f) => marketKinds.some((kind) => kind.id === f.id)) as f}
                  <td>
                    {f.entry ? `$${f.entry.value.toFixed(2)}` : '—'}
                    {#if f.entry?.detail}<small>{f.entry.detail}</small>{/if}
                  </td>
                {/each}
              </tr>
            {/each}
          </tbody>
        </table>
        {#if asOf && !Number.isNaN(asOf.getTime())}
          <p class="details-price-last-fetch">As of {asOf.toLocaleString()}</p>
        {/if}
      {/if}

      {#if activeTab === 'ebay'}
        <p class="details-price-links">
          <a href={activeUrl} target="_blank" rel="noopener noreferrer">Current eBay listings ↗</a>
          <a href={soldUrl} target="_blank" rel="noopener noreferrer">Sold eBay listings ↗</a>
        </p>
      {/if}

      {#if activeTab === 'ebay' && isAdmin}
        {#key subject}
          {#if markets.ebay}
            <EbayListings {category} {title} {owner} {priceDataJson} {apiPath} {token} onSave={onSaveData} {onRefresh} />
          {/if}
          {#if visible}
            <PasteSoldPrices {category} {ownedEdition} {soldUrl} today={today()} busy={saving} onSave={savePasted} />
          {/if}
        {/key}
      {/if}

      {#if visible}
        <div class="price-history-filters">
          <label>Edition
            <select bind:value={editionFilter}>
              <option value="">All</option>
              {#each editionsFor(category) as edition}<option value={edition.id}>{edition.label}</option>{/each}
            </select>
          </label>
          <label>Price type
            <select bind:value={kindFilter}>
              <option value="">All</option>
              {#each KINDS as kind}<option value={kind.id}>{kind.label}</option>{/each}
            </select>
          </label>
          <label>Range
            <select bind:value={rangeDays}>
              <option value={0}>All time</option>
              <option value={30}>30 days</option>
              <option value={90}>90 days</option>
              <option value={365}>1 year</option>
            </select>
          </label>
        </div>

        {#if shown.length}
          <PriceHistoryChart points={shown} {category} />
          <details class="price-history-points">
            <summary>Recorded prices ({shown.length})</summary>
            <ul>
              {#each [...shown].reverse() as point (point.id)}
                <li>
                  <span>{point.recorded_on}</span>
                  <span>{editionLabel(category, point.edition)}, {point.kind}{point.origin === 'logged' ? ' (yours)' : ''}</span>
                  <strong>${point.value.toFixed(2)}</strong>
                  {#if isAdmin}
                    <button
                      type="button"
                      aria-label="Delete {point.recorded_on} {editionLabel(category, point.edition)} price"
                      disabled={saving}
                      on:click={() => send(`/api/price-history/${point.id}`, { method: 'DELETE' })}
                    >×</button>
                  {/if}
                </li>
              {/each}
            </ul>
          </details>
        {:else}
          <p class="details-price-last-fetch">
            {tabPoints.length ? 'No prices match these filters.' : 'No price history yet. Each price fetch adds a point.'}
          </p>
        {/if}

        {#if isAdmin}
          <form class="price-history-log" aria-label="Log a price" on:submit|preventDefault={logPrice} novalidate>
            <label>Price ($)<input type="text" inputmode="decimal" autocomplete="off" bind:value={logValue} /></label>
            <label>Date<input type="date" bind:value={logDate} max={today()} /></label>
            <label>Edition
              <select value={logEdition || ownedEdition || editionsFor(category)[0].id} on:change={(event) => (logEdition = event.currentTarget.value)}>
                {#each editionsFor(category) as edition}<option value={edition.id}>{edition.label}</option>{/each}
              </select>
            </label>
            <label>Type
              <select bind:value={logKind}>
                <option value="sold">Sold</option>
                <option value="asking">Asking</option>
              </select>
            </label>
            <button type="submit" class="details-price-action" disabled={saving}>Log price</button>
          </form>
        {/if}
      {/if}

      {#if error}<p class="details-price-error" role="alert">{error}</p>{/if}
    </div>
  </div>
{/if}
