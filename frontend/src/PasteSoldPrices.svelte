<script lang="ts">
  import { editionLabel, editionsFor, type Edition } from './priceEditions';
  import { median, parsePastedSales, type PastedSale } from './soldPaste';

  export let category: 'Games' | 'Music';
  export let ownedEdition: Edition | null;
  export let soldUrl: string;
  export let today: string;
  export let busy: boolean;
  export let onSave: (sales: PastedSale[], useAsMine: boolean) => Promise<boolean>;

  let text = '';
  let rows: (PastedSale & { keep: boolean })[] = [];
  let tooOld = 0;
  let useAsMine = false;

  function read() {
    const result = parsePastedSales(text, category, today, ownedEdition ?? editionsFor(category)[0].id);
    rows = result.sales.map((sale) => ({ ...sale, keep: true }));
    tooOld = result.tooOld;
  }

  $: kept = rows.filter((row) => row.keep);
  $: medians = editionsFor(category).flatMap(({ id }) => {
    const values = kept.filter((row) => row.edition === id).map((row) => row.value);
    return values.length ? [{ id, value: median(values), count: values.length }] : [];
  });

  async function save() {
    if (await onSave(kept, useAsMine)) {
      text = '';
      rows = [];
      tooOld = 0;
    }
  }
</script>

<details class="price-paste">
  <summary>Paste sold results</summary>
  <p class="details-price-last-fetch">
    Open the <a href={soldUrl} target="_blank" rel="noopener noreferrer">sold listings ↗</a>, select the page
    (Ctrl+A), copy, and paste below. This app sends nothing to eBay.
  </p>
  <textarea rows="4" aria-label="Copied sold results" placeholder="Paste here" bind:value={text} on:input={read}></textarea>
  {#if rows.length}
    <ul>
      {#each rows as row}
        <li>
          <input type="checkbox" bind:checked={row.keep} aria-label="Include ${row.value.toFixed(2)} sold {row.date}" />
          <span class="price-paste-title">{row.title || 'Sale'}<small>{row.date}</small></span>
          <strong>${row.value.toFixed(2)}</strong>
          <select bind:value={row.edition} aria-label="Edition of the ${row.value.toFixed(2)} sale">
            {#each editionsFor(category) as edition}<option value={edition.id}>{edition.label}</option>{/each}
          </select>
        </li>
      {/each}
    </ul>
    <p class="details-price-last-fetch">
      {medians.map((entry) => `${editionLabel(category, entry.id)}: $${entry.value.toFixed(2)} median of ${entry.count}`).join(' · ')}
    </p>
    <label class="price-paste-mine"><input type="checkbox" bind:checked={useAsMine} /> Also use the median as my price</label>
    <button type="button" class="details-price-action" disabled={busy || !kept.length} on:click={save}>
      Save {kept.length} price{kept.length === 1 ? '' : 's'}
    </button>
  {:else if text.trim()}
    <p class="details-price-last-fetch">No prices found in that text.</p>
  {/if}
  {#if tooOld}
    <p class="details-price-last-fetch">{tooOld} sale{tooOld === 1 ? '' : 's'} older than a year left out.</p>
  {/if}
</details>
