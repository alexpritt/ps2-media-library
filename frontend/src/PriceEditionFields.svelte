<script lang="ts">
  import {
    EDITIONS, editionLabel, effectiveEdition, manualValue, parsePriceData, priceSearchUrl, targetPrice, type Edition,
  } from './priceEditions';

  export let category: 'Games' | 'Music';
  export let title: string;
  export let owner: string;
  export let tags: string;
  export let priceDataJson: string | null | undefined;
  export let ownedEdition: string;
  export let manualPrices: Partial<Record<Edition, string>>;
  export let forgetListing: boolean;
  export let settings: { barcode?: string; target?: string } = {};
  export let onSettings: (settings: { barcode?: string; target?: string }) => void;
  export let showTarget = false;

  $: data = parsePriceData(priceDataJson);
  $: automatic = effectiveEdition({ category, title, tags, owned_edition: null }, data);
  $: remembered = Boolean(data.pinned_url || data.pinned_release_id);

  function fetched(edition: Edition) {
    const value = (data.average as Record<string, { value?: unknown }> | undefined)?.[edition]?.value;
    return typeof value === 'number' ? value.toFixed(2) : '';
  }

  function setManual(edition: Edition, value: string) {
    manualPrices = { ...manualPrices, [edition]: value };
  }
</script>

<fieldset class="admin-price-fields">
  <legend>Price &amp; edition</legend>
  <div class="form-field">
    <label for="admin-owned-edition">Edition I own</label>
    <select id="admin-owned-edition" bind:value={ownedEdition}>
      <option value="">Automatic ({editionLabel(category, automatic)})</option>
      {#each EDITIONS[category] as edition}
        <option value={edition.id}>{edition.label}</option>
      {/each}
    </select>
  </div>
  <div class="admin-price-inputs">
    {#each EDITIONS[category] as edition}
      <div class="form-field">
        <label for="admin-price-{edition.id}">{edition.label} price ($)</label>
        <input
          id="admin-price-{edition.id}"
          type="text"
          inputmode="decimal"
          autocomplete="off"
          value={manualPrices[edition.id] ?? manualValue(data, edition.id)?.toFixed(2) ?? ''}
          placeholder={fetched(edition.id) ? `Fetched: ${fetched(edition.id)}` : 'Not priced'}
          on:input={(event) => setManual(edition.id, event.currentTarget.value)}
        />
      </div>
    {/each}
  </div>
  <p class="admin-price-hint">
    A price typed here replaces the fetched one and survives later fetches. Clear the box to use the fetched price again.
  </p>
  <div class="admin-price-inputs">
    <div class="form-field">
      <label for="admin-price-barcode">Barcode (UPC/EAN)</label>
      <input
        id="admin-price-barcode"
        type="text"
        inputmode="numeric"
        autocomplete="off"
        value={settings.barcode ?? (typeof data.barcode === 'string' ? data.barcode : '')}
        placeholder="Improves price matching"
        on:input={(event) => onSettings({ ...settings, barcode: event.currentTarget.value })}
      />
    </div>
    {#if showTarget}
      <div class="form-field">
        <label for="admin-price-target">Target price ($)</label>
        <input
          id="admin-price-target"
          type="text"
          inputmode="decimal"
          autocomplete="off"
          value={settings.target ?? targetPrice(data)?.toFixed(2) ?? ''}
          placeholder="Highlight at or below"
          on:input={(event) => onSettings({ ...settings, target: event.currentTarget.value })}
        />
      </div>
    {/if}
  </div>
  {#if remembered}
    <label class="admin-price-forget">
      <input type="checkbox" bind:checked={forgetListing} />
      Forget the listing I chose and match automatically next time
    </label>
  {/if}
  {#if title.trim()}
    <a class="admin-price-link" href={priceSearchUrl(category, title, owner)} target="_blank" rel="noopener noreferrer">
      Look up on {category === 'Games' ? 'PriceCharting' : 'Discogs'} ↗
    </a>
  {/if}
</fieldset>
