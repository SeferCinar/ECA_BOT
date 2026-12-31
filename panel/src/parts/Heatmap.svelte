<script lang="ts">
  import { heatText, hourName, HOURS, levelOf, WEEKDAYS } from "../lib/charts";
  import Chart from "./Chart.svelte";

  const DAYS = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"];
  const CELL = 10;
  // By level. Not by colour: behind it is the cover, which can be of any.
  const SIZES = [2, 4, 5.5, 7, 9] as const;

  /** When songs were played: a row for each day of the week, a column for each hour. */
  let { heatmap }: { heatmap: number[][] } = $props();

  const counts = $derived(heatmap.flat());
  const most = $derived(Math.max(...counts));
  const placeOf = (index: number) => [index % HOURS, Math.floor(index / HOURS)] as const;

  /** A square in the middle of its place. */
  function cellOf(index: number, size: number) {
    const [x, y] = placeOf(index).map((place) => (place + 0.5) * CELL - size / 2);
    return { x, y, width: size, height: size, rx: 1 };
  }
</script>

<div class="map">
  <div class="days mute" aria-hidden="true">
    {#each DAYS as day (day)}<span>{day}</span>{/each}
  </div>
  <div class="chart">
    <Chart
      label="Günlere ve saatlere göre şarkılar"
      {counts}
      columns={HOURS}
      textOf={(index) => {
        const [hour, day] = placeOf(index);
        return heatText(day, hour, counts[index]!);
      }}
    >
      {#snippet children(chosen)}
        <svg viewBox="0 0 {HOURS * CELL} {WEEKDAYS.length * CELL}" aria-hidden="true">
          {#each counts as count, index (index)}
            <rect class={{ none: !count }} {...cellOf(index, SIZES[levelOf(count, most)])} />
          {/each}
          {#if chosen !== null}<rect class="chosen" {...cellOf(chosen, CELL)} />{/if}
        </svg>
      {/snippet}
    </Chart>
  </div>
  <p class="hours mute digits" aria-hidden="true">
    {#each [0, 6, 12, 18] as hour (hour)}<span>{hourName(hour)}</span>{/each}
  </p>
</div>
<!-- Not the table itself: it would take the room that it needs. -->
<div class="unseen">
  <table>
    <caption>Günlere ve saatlere göre şarkılar</caption>
    <thead>
      <tr>
        <th>Gün</th>
        {#each { length: HOURS }, hour (hour)}<th>{hourName(hour)}</th>{/each}
      </tr>
    </thead>
    <tbody>
      {#each heatmap as row, day (day)}
        <tr>
          <th scope="row">{WEEKDAYS[day]}</th>
          {#each row as count, hour (hour)}<td>{count}</td>{/each}
        </tr>
      {/each}
    </tbody>
  </table>
</div>

<style>
  .map {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    column-gap: 8px;
    max-width: 640px;
  }

  .chart {
    display: contents;
  }

  .chart > :global(p) {
    grid-column: 1 / 3;
  }

  .chart > :global([role="slider"]) {
    grid-row: 2;
    grid-column: 2;
  }

  .days {
    display: grid;
    grid-row: 2;
    grid-template-rows: repeat(7, minmax(0, 1fr));
    align-items: center;
    font-size: var(--tiny);
    line-height: 1;
  }

  svg {
    display: block;
    width: 100%;
  }

  rect {
    fill: var(--ink);
  }

  .none {
    fill: var(--track);
  }

  .chosen {
    fill: none;
    stroke: var(--ink);
  }

  .hours {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    grid-column: 2;
    margin-top: 6px;
    font-size: var(--tiny);
  }
</style>
