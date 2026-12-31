<script lang="ts">
  import { untrack } from "svelte";
  import { numberOf } from "../lib/charts";
  import type { Stats } from "../lib/types";
  import Heatmap from "./Heatmap.svelte";
  import Ranking from "./Ranking.svelte";
  import SongList from "./SongList.svelte";
  import Timeline from "./Timeline.svelte";

  /** The statistics of a period with songs. Another answer needs another report: this one keeps
   * what it began with, as the charts can still look at it while it is taken away. */
  let { answer }: { answer: Stats } = $props();
  const report = untrack(() => answer);
</script>

<section>
  <h2>Dinlenen süre</h2>
  <Timeline timeline={report.timeline} unit={report.unit} />
</section>
{@render songs("En çok çalınan şarkılar", report.songs)}
<div class="pair">
  {#if report.artists.length}
    <section>
      <h2>Sanatçılar</h2>
      <Ranking rows={report.artists} unknown="Bilinmeyen sanatçı" />
    </section>
  {/if}
  {#if report.people.length}
    <section>
      <h2>En çok ekleyenler</h2>
      <Ranking rows={report.people} unknown="Adı bilinmeyen" />
    </section>
  {/if}
</div>
<section>
  <h2>Günler ve saatler</h2>
  <Heatmap heatmap={report.heatmap} />
</section>
{@render songs("En çok geçilen şarkılar", report.skipped)}

{#snippet songs(title: string, counted: Stats["songs"])}
  {#if counted.length}
    <section class="songs">
      <h2>{title}</h2>
      <SongList
        songs={counted.map(({ track }) => track)}
        notes={counted.map(({ count }) => ({ when: `${numberOf(count)} kez`, who: "" }))}
      />
    </section>
  {/if}
{/snippet}

<style>
  section {
    margin-top: 28px;
  }

  h2 {
    margin-bottom: 8px;
  }

  .pair {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 240px), 1fr));
    column-gap: 40px;
  }

  @media (max-width: 47.4375em) {
    .songs {
      --row: 4.75rem; /* how often is a line of its own */
    }
  }
</style>
