<script lang="ts">
  import { editionLabel } from './priceEditions';
  import type { PricePoint } from './priceHistory';

  export let points: PricePoint[];
  export let category: string;

  const WIDTH = 320;
  const HEIGHT = 140;
  const LEFT = 46;
  const RIGHT = 8;
  const TOP = 8;
  const BOTTOM = 20;

  const day = (value: string) => Date.parse(`${value}T00:00:00Z`);

  $: values = points.map((point) => point.value);
  $: padding = (Math.max(...values) - Math.min(...values)) * 0.1 || Math.max(...values) * 0.1;
  $: low = Math.max(0, Math.min(...values) - padding);
  $: high = Math.max(...values) + padding;
  $: days = points.map((point) => day(point.recorded_on));
  $: first = Math.min(...days);
  $: last = Math.max(...days);
  $: x = (value: string) => first === last
    ? (LEFT + WIDTH - RIGHT) / 2
    : LEFT + ((day(value) - first) / (last - first)) * (WIDTH - LEFT - RIGHT);
  $: y = (value: number) => TOP + ((high - value) / (high - low || 1)) * (HEIGHT - TOP - BOTTOM);
  $: series = Object.values(points.reduce<Record<string, PricePoint[]>>((all, point) => {
    (all[`${point.edition} ${point.kind}`] ??= []).push(point);
    return all;
  }, {})).map((list) => [...list].sort((a, b) => a.recorded_on.localeCompare(b.recorded_on)));
  $: shortDate = (value: number) => new Date(value).toLocaleDateString(undefined, {
    timeZone: 'UTC', month: 'short', day: 'numeric', year: '2-digit',
  });
  $: describe = (point: PricePoint) =>
    `${point.recorded_on}: ${editionLabel(category, point.edition)} ${point.kind} $${point.value.toFixed(2)}`;
</script>

<figure class="price-chart">
  <svg viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="Price over time, {points.length} recorded prices">
    {#each [high, (high + low) / 2, low] as tick}
      <line class="price-chart-grid" x1={LEFT} x2={WIDTH - RIGHT} y1={y(tick)} y2={y(tick)} />
      <text x={LEFT - 4} y={y(tick) + 3} text-anchor="end">${tick.toFixed(tick < 100 ? 2 : 0)}</text>
    {/each}
    <text x={LEFT} y={HEIGHT - 6}>{shortDate(first)}</text>
    {#if last !== first}
      <text x={WIDTH - RIGHT} y={HEIGHT - 6} text-anchor="end">{shortDate(last)}</text>
    {/if}
    {#each series as list}
      <g class="price-chart-series price-color--{list[0].edition} is-{list[0].kind}">
        <polyline points={list.map((point) => `${x(point.recorded_on)},${y(point.value)}`).join(' ')} />
        {#each list as point}
          <circle cx={x(point.recorded_on)} cy={y(point.value)} r="2.5"><title>{describe(point)}</title></circle>
        {/each}
      </g>
    {/each}
  </svg>
  <figcaption>
    {#each series as list}
      <span class="price-chart-key price-color--{list[0].edition} is-{list[0].kind}">
        {editionLabel(category, list[0].edition)} {list[0].kind}
      </span>
    {/each}
  </figcaption>
</figure>
