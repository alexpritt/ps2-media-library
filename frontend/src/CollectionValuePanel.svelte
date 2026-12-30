<script lang="ts">
  export let apiPath: (path: string) => string;
  export let token: string;

  type Snapshot = { recorded_on: string; category: 'Games' | 'Music'; value: number; items: number; priced: number };
  let snapshots: Snapshot[] = [];
  let loaded = false;
  let busy = false;
  let error = '';

  const WIDTH = 320;
  const HEIGHT = 110;
  const headers = () => ({ Authorization: `Bearer ${token}` });

  async function load() {
    busy = true;
    error = '';
    try {
      const response = await fetch(apiPath('/api/collection/value-history'), { headers: headers() });
      const payload = response.ok ? await response.json() : null;
      if (!Array.isArray(payload)) throw new Error();
      snapshots = payload;
      loaded = true;
    } catch {
      error = 'Could not load the collection value.';
    } finally {
      busy = false;
    }
  }

  async function download() {
    error = '';
    try {
      const response = await fetch(apiPath('/api/price-history/export.csv'), { headers: headers() });
      if (!response.ok) throw new Error();
      const link = document.createElement('a');
      link.href = URL.createObjectURL(await response.blob());
      link.download = 'price-history.csv';
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch {
      error = 'Could not export the price history.';
    }
  }

  $: days = snapshots.map((point) => Date.parse(point.recorded_on));
  $: first = Math.min(...days);
  $: span = Math.max(...days) - first;
  $: highest = Math.max(1, ...snapshots.map((point) => point.value));
  $: series = (['Games', 'Music'] as const).flatMap((category) => {
    const points = snapshots.filter((point) => point.category === category).map((point) => ({
      ...point,
      x: span ? 6 + ((Date.parse(point.recorded_on) - first) / span) * (WIDTH - 12) : WIDTH / 2,
      y: HEIGHT - 6 - (point.value / highest) * (HEIGHT - 12),
    }));
    return points.length ? [{ category, points, latest: points[points.length - 1] }] : [];
  });
</script>

<section class="collection-value" aria-label="Collection value and export">
  <h3>Collection Value &amp; Export</h3>
  <div class="collection-value-actions">
    <button type="button" class="ghost" disabled={busy} on:click={load}>Show value over time</button>
    <button type="button" class="ghost" on:click={download}>Export price history (CSV)</button>
  </div>
  {#if loaded}
    {#if series.length}
      <svg viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="Collection value over time">
        {#each series as line}
          <polyline class="collection-value-line collection-value-line--{line.category}" points={line.points.map((point) => `${point.x},${point.y}`).join(' ')} />
          {#each line.points as point}
            <circle class="collection-value-dot collection-value-line--{line.category}" cx={point.x} cy={point.y} r="2.5">
              <title>{line.category} {point.recorded_on}: ${point.value.toFixed(2)}</title>
            </circle>
          {/each}
        {/each}
      </svg>
      <ul>
        {#each series as line}
          <li class="collection-value-key collection-value-line--{line.category}">
            {line.category}: <strong>${line.latest.value.toFixed(2)}</strong>
            ({line.latest.priced} of {line.latest.items} priced)
          </li>
        {/each}
      </ul>
      <p>One point per day, kept for a year.</p>
    {:else}
      <p>Nothing is priced yet.</p>
    {/if}
  {/if}
  {#if error}<p class="fetch-tool-error" role="alert">{error}</p>{/if}
</section>
