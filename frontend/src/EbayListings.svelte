<script lang="ts">
  import { editionLabel, parsePriceData, withExcludedListings, type Edition } from './priceEditions';

  export let category: 'Games' | 'Music';
  export let title: string;
  export let owner: string;
  export let priceDataJson: string | null | undefined;
  export let apiPath: (path: string) => string;
  export let token: string;
  export let onSave: (priceDataJson: string) => Promise<boolean>;
  export let onRefresh: () => Promise<void>;

  type Row = { item_id: string; title: string; price: number; url: string; edition: Edition | null; excluded: boolean };
  let groups: { label: string; rows: Row[] }[] | null = null;
  let busy = false;
  let error = '';

  async function load() {
    busy = true;
    error = '';
    try {
      const response = await fetch(apiPath('/api/pricing/ebay-listings'), {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title, category, price_data_json: priceDataJson ?? null,
          platform: category === 'Games' ? owner : null, artist: category === 'Music' ? owner : null,
        }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        error = typeof payload?.detail === 'string' ? payload.detail : 'Could not load the listings.';
        return;
      }
      groups = [{ label: 'Asking', rows: payload.active }, { label: 'Sold', rows: payload.sold }]
        .filter((group) => group.rows.length);
    } catch {
      error = 'Could not load the listings.';
    } finally {
      busy = false;
    }
  }

  async function save() {
    busy = true;
    error = '';
    try {
      const rows = (groups ?? []).flatMap((group) => group.rows);
      const shown = new Set(rows.map((row) => row.item_id));
      const saved = parsePriceData(priceDataJson).ebay_excluded;
      const earlier = Array.isArray(saved) ? saved.filter((id): id is string => typeof id === 'string' && !shown.has(id)) : [];
      const excluded = [...new Set([...rows.filter((row) => row.excluded && row.item_id).map((row) => row.item_id), ...earlier])];
      if (!await onSave(withExcludedListings(priceDataJson, excluded.slice(0, 200)))) {
        error = 'Could not save your choices.';
        return;
      }
      await onRefresh();
      groups = null;
    } finally {
      busy = false;
    }
  }
</script>

<div class="price-listings">
  {#if !groups}
    <button type="button" class="details-price-action" disabled={busy} on:click={load}>Which listings counted?</button>
  {:else}
    {#each groups as group}
      <h4>{group.label}</h4>
      <ul>
        {#each group.rows as row}
          <li class:is-excluded={row.excluded}>
            <input
              type="checkbox"
              checked={!row.excluded}
              disabled={!row.edition}
              aria-label="Count {row.title}"
              on:change={(event) => (row.excluded = !event.currentTarget.checked)}
            />
            <a href={row.url} target="_blank" rel="noopener noreferrer">{row.title}</a>
            <span>{row.edition ? editionLabel(category, row.edition) : 'Edition not stated'}</span>
            <strong>${row.price.toFixed(2)}</strong>
          </li>
        {/each}
      </ul>
    {:else}
      <p class="details-price-last-fetch">No listings matched this item.</p>
    {/each}
    <button type="button" class="details-price-action" disabled={busy || !groups.length} on:click={save}>Save and refresh price</button>
    <button type="button" class="details-price-action" on:click={() => (groups = null)}>Close list</button>
  {/if}
  {#if error}<p class="details-price-error" role="alert">{error}</p>{/if}
</div>
