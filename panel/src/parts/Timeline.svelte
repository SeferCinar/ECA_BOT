<script lang="ts">
  import { barsOf, sliceName } from "../lib/charts";
  import { spanOf } from "../lib/format";
  import type { Slice } from "../lib/types";
  import Chart from "./Chart.svelte";

  const HEIGHT = 120;

  /** How long was listened, on each day or in each month. */
  let { timeline, unit }: { timeline: Slice[]; unit: "day" | "month" } = $props();

  let width = $state(0);
  const bars = $derived(barsOf(timeline, width, HEIGHT));
  const timeOf = ({ seconds }: Slice) => (seconds ? spanOf(Math.round(seconds)) : "hiç");
  const [first, last] = $derived([timeline[0]!, timeline.at(-1)!]);
</script>

<Chart
  label="Dinlenen süre"
  counts={timeline.map((slice) => slice.seconds)}
  textOf={(index) => `${sliceName(timeline[index]!, unit)}: ${timeOf(timeline[index]!)}`}
>
  {#snippet children(chosen)}
    <div class="bars" bind:clientWidth={width}>
      <svg {width} height={HEIGHT} aria-hidden="true">
        {#each bars as bar, index (index)}
          <rect {...bar} rx={Math.min(4, bar.width / 4)} class={{ dim: chosen !== null && chosen !== index }} />
        {/each}
      </svg>
    </div>
  {/snippet}
</Chart>
<p class="mute" aria-hidden="true">
  <span>{sliceName(first, unit)}</span>
  {#if timeline.length > 1}<span>{sliceName(last, unit)}</span>{/if}
</p>
<!-- Not the table itself: it would take the room that it needs. -->
<div class="unseen">
  <table>
    <caption>Dinlenen süre</caption>
    <thead><tr><th>{unit === "day" ? "Gün" : "Ay"}</th><th>Süre</th></tr></thead>
    <tbody>
      {#each timeline as slice (slice.start)}
        <tr><th scope="row">{sliceName(slice, unit)}</th><td>{timeOf(slice)}</td></tr>
      {/each}
    </tbody>
  </table>
</div>

<style>
  .bars {
    border-bottom: 1px solid var(--track);
  }

  svg {
    display: block;
  }

  rect {
    fill: var(--ink);
  }

  .dim {
    opacity: 0.4;
  }

  p {
    display: flex;
    justify-content: space-between;
    margin-top: 6px;
    font-size: var(--tiny);
  }
</style>
