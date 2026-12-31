<script lang="ts">
  import { recap } from "../lib/recaps.svelte";
  import Failure from "./Failure.svelte";
  import Waiting from "./Waiting.svelte";

  /** What the recap of openRecap() would say. For the inside of a dialog. */
  const view = $derived(recap.answer?.recap);
</script>

<p class="unseen" role="status">{recap.isOpen ? "Yükleniyor" : ""}</p>
{#if recap.failure !== null}
  <Failure text={recap.failure} onretry={() => recap.again()} />
{:else if recap.isOpen}
  <Waiting of="songs" count={5} />
{:else if view}
  <h2>{view.title}</h2>
  <p>{view.intro}</p>
  {#each view.sections as { title, lines } (title)}
    <h3>{title}</h3>
    <ul>
      {#each lines as line, index (index)}<li dir="auto">{line}</li>{/each}
    </ul>
  {/each}
{:else}
  <p>Bu dönemde hiç şarkı çalınmadı. Böyle bir dönemde özet gönderilmez.</p>
{/if}

<style>
  p {
    margin-top: 6px;
    white-space: pre-line;
  }

  h3 {
    margin: 16px 0 4px;
    font-size: var(--body);
  }

  li {
    padding: 2px 0;
    overflow-wrap: anywhere;
  }
</style>
