<script context="module" lang="ts">
  export type MusicReleaseData = {
    title: string; artist: string; genre: string; release_date: string | null;
    year_released: number | null; notes: string; images: string[];
    source_url: string; status_note: string;
  };
</script>
<script lang="ts">
  export let title = '';
  export let artist = '';
  export let searchUrl: string;
  export let dataUrl: string;
  export let headers: Record<string, string>;
  export let apply: (data: MusicReleaseData, image: string | null) => void;
  let source = 'musicbrainz';
  let busy = false;
  let error = '';
  let results: Array<{ release_id: string; title: string; artist: string; date: string; country: string; edition: string; source: string }> = [];
  let selected: MusicReleaseData | null = null;
  let image: string | null = null;
  let requestId = 0;
  let searchedTitle = '';
  let searchedArtist = '';
  $: if (title !== searchedTitle || artist !== searchedArtist) {
    requestId += 1;
    results = [];
    selected = null;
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

  async function search() {
    const id = ++requestId;
    busy = true;
    error = '';
    selected = null;
    results = [];
    try {
      const data = await request(searchUrl, { title, artist, source });
      if (id !== requestId) return;
      results = data.results;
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
</script>

<section class="release-picker" aria-label="Vinyl release lookup">
  <h3>Find your vinyl pressing</h3>
  <p>Choose the actual edition before applying artwork. This updates the draft only.</p>
  <label>
    Release source
    <select bind:value={source} disabled={busy} on:change={() => { results = []; selected = null; error = ''; }}>
      <option value="musicbrainz">MusicBrainz / Cover Art Archive</option>
      <option value="discogs">Discogs (backend token required)</option>
    </select>
  </label>
  <button type="button" disabled={busy || !title.trim() || !artist.trim()} on:click={search}>
    {busy ? 'Looking up release…' : 'Search vinyl releases'}
  </button>
  {#if error}<p role="alert" class="admin-error">{error}</p>{/if}
  {#if results.length}
    <ul class="release-results">
      {#each results as release}
        <li><button type="button" disabled={busy} on:click={() => select(release.release_id)}>
          <strong>{release.title}</strong>
          <span>{[release.date, release.country, release.edition].filter(Boolean).join(' · ') || 'Edition unspecified'}</span>
        </button></li>
      {/each}
    </ul>
  {/if}
  {#if selected}
    <p><a href={selected.source_url} target="_blank" rel="noreferrer">Verify this release</a></p>
    <div class="release-covers">
      {#each selected.images as url}
        <button type="button" class:selected={image === url} aria-label="Select this release cover" aria-pressed={image === url} on:click={() => image = url}>
          <img src={url} alt={`${selected.title} release cover`} />
        </button>
      {/each}
    </div>
    {#if selected.status_note}<p role="status">{selected.status_note}</p>{/if}
    <button type="button" on:click={() => { if (selected) apply(selected, image); }}>Apply release to draft</button>
  {/if}
</section>
