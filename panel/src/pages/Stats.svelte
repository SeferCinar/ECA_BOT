<script lang="ts">
  import { summaryOf } from "../lib/charts";
  import { go, hrefOf, PAGES, route } from "../lib/route.svelte";
  import { openStats, periodIn, PERIODS, stats, type Period } from "../lib/stats.svelte";
  import Failure from "../parts/Failure.svelte";
  import Report from "../parts/Report.svelte";
  import Waiting from "../parts/Waiting.svelte";

  const period = $derived(periodIn(route.query));
  $effect(() => openStats(period));
  const answer = $derived(stats.answer);
</script>

<h1>{PAGES.stats}</h1>
<div class="periods" role="group" aria-label="Dönem">
  {#each Object.entries(PERIODS) as [name, label] (name)}
    <button
      class={["pill", name === period && "on"]}
      aria-pressed={name === period}
      onclick={() => go(hrefOf("stats", { period: name as Period }), true)}>{label}</button
    >
  {/each}
</div>

<p role="status" class={{ unseen: !answer }}>
  {#if answer?.plays}{summaryOf(answer)}
  {:else if answer}
    Bu dönemde hiç şarkı çalınmadı.{#if period !== "all"}&nbsp;Daha uzun bir dönem seç.{/if}
  {:else if stats.isOpen}Yükleniyor{/if}
</p>
{#if stats.failure !== null}
  <Failure text={stats.failure} onretry={() => stats.again()} />
{:else if !answer}
  <Waiting of="songs" count={8} />
{:else if answer.plays}
  {#key answer}<Report {answer} />{/key}
{/if}

<style>
  .periods {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin: 14px 0 12px;
  }
</style>
