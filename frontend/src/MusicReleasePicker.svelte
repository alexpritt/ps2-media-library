<script context="module" lang="ts">
  export type MusicReleaseData = {
    title: string; artist: string; genre: string; release_date: string | null;
    year_released: number | null; notes: string; images: string[];
    source_url: string; status_note: string;
    edition?: string; suggested_tags?: string[];
  };
</script>
<script lang="ts">
  export let title = '';
  export let artist = '';
  export let notes = '';
  export let searchUrl: string;
  export let dataUrl: string;
  export let headers: Record<string, string>;
  export let apply: (data: MusicReleaseData, image: string | null, tags: string[]) => void;
  let source = 'discogs';
  let busy = false;
  let error = '';
  let results: Array<{ release_id: string; title: string; artist: string; date: string; country: string; edition: string; source: string; label?: string; catalog_number?: string }> = [];
  let selected: MusicReleaseData | null = null;
  let selectedTags: string[] = [];
  let page = 0;
  let hasMore = false;
  let image: string | null = null;
  let failedImages: string[] = [];
  let requestId = 0;
  let searchedTitle = '';
  let searchedArtist = '';
  // Match the release-link format used by selected_music_release on the backend.
  $: recordedReleases = Array.from(
    notes.matchAll(/^\s*Release:\s*(https:\/\/(?:musicbrainz\.org\/release\/[0-9a-f-]{36}|www\.discogs\.com\/release\/[1-9]\d*))\s*$/gim),
    match => match[1].toLowerCase(),
  );
  $: releaseConflict = selected !== null
    && recordedReleases.some(url => url !== selected?.source_url.toLowerCase());
  $: if (title !== searchedTitle || artist !== searchedArtist) {
    requestId += 1;
    results = [];
    selected = null;
    selectedTags = [];
    page = 0;
    hasMore = false;
    image = null;
    failedImages = [];
    error = '';
    busy = false;
    searchedTitle = title;
    searchedArtist = artist;
  }

  async function request(url: string, body: object) {
    const response = await fetch(url, { method: 'POST', headers, body: JSON.stringify(body) });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Release lookup failed (${response.status}).`);
    return data;
  }

  async function search(append = false) {
    const id = ++requestId;
    busy = true;
    error = '';
    if (!append) {
      selected = null;
      selectedTags = [];
      failedImages = [];
      results = [];
      page = 0;
      hasMore = false;
    }
    try {
      const nextPage = page + 1;
      const data = await request(searchUrl, { title, artist, source, page: nextPage });
      if (id !== requestId) return;
      results = append ? [...results, ...data.results] : data.results;
      page = nextPage;
      hasMore = data.has_more === true;
      if (!results.length) error = 'No vinyl releases found. Refine the album title or artist, or upload your own cover photograph.';
    } catch (failure) {
      if (id === requestId) error = failure instanceof Error ? failure.message : 'Release search failed.';
    } finally {
      if (id === requestId) busy = false;
    }
  }

  async function select(release_id: string) {
    const id = ++requestId;
    busy = true;
    error = '';
    selected = null;
    selectedTags = [];
    failedImages = [];
    try {
      const data = await request(dataUrl, { release_id, source });
      if (id !== requestId) return;
      selected = data;
      image = data.images[0] ?? null;
    } catch (failure) {
      if (id === requestId) error = failure instanceof Error ? failure.message : 'Release lookup failed.';
    } finally {
      if (id === requestId) busy = false;
    }
  }

  function markImageFailed(url: string) {
    failedImages = [...failedImages, url];
    if (image === url) image = selected?.images.find(candidate => !failedImages.includes(candidate)) ?? null;
  }
</script>

<section class="release-picker" aria-label="Vinyl release lookup">
  <h3>Find your vinyl pressing</h3>
  <p>Search by title and artist, compare editions, then review and apply the matching release. Nothing is saved until you save the form.</p>
  <label>
    Release source
    <select bind:value={source} disabled={busy} on:change={() => { results = []; selected = null; selectedTags = []; page = 0; hasMore = false; error = ''; }}>
      <option value="discogs">Discogs (backend token required)</option>
      <option value="musicbrainz">MusicBrainz / Cover Art Archive</option>
    </select>
  </label>
  <button type="button" disabled={busy || !title.trim() || !artist.trim()} on:click={() => search()}>
    {busy ? 'Looking up release…' : 'Search vinyl releases'}
  </button>
  {#if error}<p role="alert" class="admin-error">{error}</p>{/if}
  {#if results.length}
    <ul class="release-results">
      {#each results as release}
        <li><button type="button" disabled={busy} on:click={() => select(release.release_id)}>
          <strong>{release.title}</strong>
          <span>{[release.date, release.country, release.edition].filter(Boolean).join(' · ') || 'Edition unspecified'}</span>
          {#if release.label || release.catalog_number}<span>{[release.label, release.catalog_number && `Cat#: ${release.catalog_number}`].filter(Boolean).join(' · ')}</span>{/if}
        </button></li>
      {/each}
    </ul>
    {#if hasMore}<button type="button" disabled={busy} on:click={() => search(true)}>Load more releases</button>{/if}
  {/if}
  {#if selected}
    {#if selected.edition}<p><strong>Edition:</strong> {selected.edition}</p>{/if}
    <p><a href={selected.source_url} target="_blank" rel="noreferrer">Verify this release</a></p>
    <div class="release-covers">
      {#each selected.images as url}
        <button type="button" class:selected={image === url} disabled={failedImages.includes(url)} aria-label="Select this release cover" aria-pressed={image === url} on:click={() => image = url}>
          <img src={url} alt={`${selected.title} release cover`} on:error={() => markImageFailed(url)} />
        </button>
      {/each}
    </div>
    {#if selected.status_note}<p role="status">{selected.status_note}</p>{/if}
    {#if failedImages.length}<p role="status">Some release artwork could not be loaded and will not be applied. Upload a photograph if needed.</p>{/if}
    {#if releaseConflict}
      <p role="alert" class="admin-error">Remove the existing Release link from Overview and review its details and pricing before applying a different pressing.</p>
    {/if}
    {#if selected.suggested_tags?.length}
      <fieldset class="release-tag-suggestions">
        <legend>Suggested edition tags (select to add)</legend>
        <p>Suggestions come from release formats and notes; review them against your copy.</p>
        {#each selected.suggested_tags as tag}
          <label><input type="checkbox" value={tag} bind:group={selectedTags} /> {tag}</label>
        {/each}
      </fieldset>
    {/if}
    <p>After changing a pressing, review the previous details and refresh its price after saving.</p>
    <button type="button" disabled={releaseConflict} on:click={() => { if (selected) apply(selected, image, selectedTags); }}>Apply release to draft</button>
  {/if}
</section>
