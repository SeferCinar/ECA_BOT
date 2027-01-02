<script lang="ts">
  import { home, kindIn, openHome, openPicks, picks, renewPicks } from "../lib/explore";
  import { route } from "../lib/route.svelte";
  import CardGrid from "../parts/CardGrid.svelte";
  import Failure from "../parts/Failure.svelte";
  import SearchResults from "../parts/SearchResults.svelte";
  import SongList from "../parts/SongList.svelte";
  import Waiting from "../parts/Waiting.svelte";
  import type { Track } from "../lib/types";

  const MIX = 24; // songs, as in eca_bot/core/picks.py

  const q = $derived(route.query.get("q")?.trim() ?? "");
  // Songs are rows that can be added, all else leads to a page of its own.
  const sections = $derived(
    (home.answer?.sections ?? []).map(({ title, cards }) => ({
      title,
      songs: cards.map((card) => card.track).filter((track): track is Track => !!track),
      lists: cards.filter((card) => !card.track),
    })),
  );

  const shelves = $derived(picks.answer?.shelves ?? []);
  let isRenewing = $state(false);

  $effect(() => {
    if (q) return;
    openPicks();
    openHome();
  });

  async function renew() {
    isRenewing = true;
    await renewPicks();
    isRenewing = false;
  }
</script>

{#if q}
  <SearchResults {q} kind={kindIn(route.query)} />
{:else}
  <h1>Keşfet</h1>
  <p class="unseen" role="status">
    {#if home.answer}Öneriler yüklendi{:else if home.isOpen}Yükleniyor{/if}
  </p>
  {#if picks.failure !== null}
    <Failure text={picks.failure} onretry={() => picks.again()} />
  {:else if picks.isOpen}
    <section>
      <div class="head"><h2 class="wait">Sizin için</h2></div>
      <Waiting of="songs" count={MIX} isShelf />
    </section>
  {/if}
  {#each shelves as { title, songs }, index (index)}
    <section>
      <div class="head">
        <h2 dir="auto">{title}</h2>
        {#if index === 0}
          <button class="quiet" disabled={isRenewing} aria-busy={isRenewing} onclick={renew}>
            {isRenewing ? "Yenileniyor" : "Yenile"}
          </button>
        {/if}
      </div>
      <SongList {songs} isShelf />
    </section>
  {/each}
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

  .head {
    display: flex;
    gap: var(--gap);
    align-items: baseline;
    justify-content: space-between;
  }

  .head h2 {
    min-width: 0;
  }

  .head button {
    flex: none;
  }

  .title {
    height: calc(var(--sub) * 1.4 + 4px); /* as high as a heading */
  }

  .wait {
    color: var(--mute);
  }
</style>
