<script lang="ts">
  import { home, kindIn, openHome } from "../lib/explore";
  import { route } from "../lib/route.svelte";
  import CardGrid from "../parts/CardGrid.svelte";
  import Failure from "../parts/Failure.svelte";
  import SearchResults from "../parts/SearchResults.svelte";
  import SongList from "../parts/SongList.svelte";
  import Waiting from "../parts/Waiting.svelte";
  import type { Track } from "../lib/types";

  const q = $derived(route.query.get("q")?.trim() ?? "");
  // Songs are rows that can be added, all else leads to a page of its own.
  const sections = $derived(
    (home.answer?.sections ?? []).map(({ title, cards }) => ({
      title,
      songs: cards.map((card) => card.track).filter((track): track is Track => !!track),
      lists: cards.filter((card) => !card.track),
    })),
  );

  $effect(() => {
    if (!q) openHome();
  });
</script>

{#if q}
  <SearchResults {q} kind={kindIn(route.query)} />
{:else}
  <h1>Keşfet</h1>
  <p class="unseen" role="status">
    {#if home.answer}Öneriler yüklendi{:else if home.isOpen}Yükleniyor{/if}
  </p>
  {#if home.failure !== null}
    <Failure text={home.failure} onretry={() => home.again()} />
  {:else if home.answer}
    {#each sections as { title, songs, lists }, index (index)}
      <section>
        {#if title}<h2 dir="auto">{title}</h2>{/if}
        {#if songs.length}<SongList {songs} isShelf />{/if}
        {#if lists.length}<CardGrid cards={lists} isShelf />{/if}
      </section>
    {/each}
  {:else}
    <section>
      <h2 class="wait">Yükleniyor</h2>
      <Waiting of="songs" count={16} isShelf />
    </section>
    <section>
      <div class="title"></div>
      <Waiting of="cards" count={8} isShelf />
    </section>
  {/if}
{/if}

<style>
  section {
    margin-top: 18px;
  }

  h2 {
    margin-bottom: 4px;
    overflow-wrap: anywhere;
  }

  .title {
    height: calc(var(--sub) * 1.4 + 4px); /* as high as a heading */
  }

  .wait {
    color: var(--mute);
  }
</style>
