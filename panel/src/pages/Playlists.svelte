<script lang="ts">
  import { asks } from "../lib/asks.svelte";
  import { lists, openLists } from "../lib/lists.svelte";
  import { favorites } from "../lib/marks.svelte";
  import { hrefOf, PAGES } from "../lib/route.svelte";
  import { playFavorites, playList } from "../lib/songs";
  import Failure from "../parts/Failure.svelte";
  import Folder from "../parts/Folder.svelte";
  import ListRow from "../parts/ListRow.svelte";
  import Waiting from "../parts/Waiting.svelte";

  $effect(openLists);
  const all = $derived(lists.answer?.playlists ?? []);
  const liked = $derived(favorites.shown?.length);
</script>

<div class="head">
  <h1>Listeler</h1>
  <button class="pill" onclick={() => (asks.create = {})}>Yeni liste</button>
  <button class="pill" onclick={() => (asks.source = {})}>YouTube listesi ekle</button>
</div>

<p class="unseen" role="status">
  {#if lists.failure !== null}{:else if lists.isOpen}Yükleniyor
  {:else if all.length}{all.length} liste{:else}Liste yok{/if}
</p>
<ul>
  <li>
    <ListRow
      name={PAGES.favorites}
      about={liked === undefined ? "" : `${liked} şarkı`}
      href={hrefOf("favorites")}
      isEmpty={!liked}
      onplay={playFavorites}
    />
  </li>
</ul>
{#if lists.failure !== null}
  <Failure text={lists.failure} onretry={() => lists.again()} />
{:else if lists.isOpen}
  <Waiting of="songs" count={4} />
{:else if all.length}
  <ul>
    {#each all as list (list.name)}
      <li>
        <ListRow
          name={list.name}
          about={list.kind === "linked" ? "bağlı" : `${list.count ?? 0} şarkı`}
          href={hrefOf("playlist", { name: list.name })}
          isEmpty={list.count === 0}
          onplay={() => playList(list.name)}
        />
      </li>
    {/each}
  </ul>
{:else}
  <p class="mute">Henüz liste yok. Yeni bir liste oluştur ya da YouTube'dan bir tane ekle.</p>
{/if}

<section><Folder /></section>
<a href={hrefOf("blocks")}>{PAGES.blocks}</a>

<style>
  .head {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
    margin-bottom: 8px;
  }

  h1 {
    flex: 1 1 auto;
  }

  ul {
    margin-inline: -8px;
  }

  li {
    display: flex;
    gap: 4px;
    align-items: center;
    min-width: 0;
    height: var(--row);
  }

  section {
    margin-top: 28px;
  }

  a {
    display: inline-flex;
    align-items: center;
    min-height: var(--touch);
    margin-top: 18px;
    color: var(--mute);
  }
</style>
