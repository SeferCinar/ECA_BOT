<script lang="ts">
  import { numberOf } from "../lib/charts";
  import type { Counted } from "../lib/types";

  /** Names and how many songs each has, the most first. */
  let { rows, unknown }: { rows: Counted[]; unknown: string } = $props();

  const most = $derived(Math.max(...rows.map((row) => row.count)));
</script>

<ol>
  {#each rows as { name, count }, index (index)}
    <li>
      <span class="line" dir="auto" title={name}>{name || unknown}</span>
      <span class="mute digits">{numberOf(count)}<span class="unseen"> şarkı</span></span>
      <span class="bar" style:width="{(count / most) * 100}%"></span>
    </li>
  {/each}
</ol>

<style>
  li {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 5px var(--gap);
    padding: 7px 0;
  }

  .bar {
    grid-column: 1 / 3;
    min-width: 3px;
    height: 3px;
    border-radius: 2px;
    background: var(--ink);
  }
</style>
