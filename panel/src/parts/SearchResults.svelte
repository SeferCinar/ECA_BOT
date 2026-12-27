<script lang="ts">
  import {
    files,
    found,
    KINDS,
    search,
    searchFiles,
    songsOf,
    type Kind,
  } from "../lib/explore";
  import { hrefOf } from "../lib/route.svelte";
  import type { Track } from "../lib/types";
  import CardGrid from "./CardGrid.svelte";
  import Failure from "./Failure.svelte";
  import SongList from "./SongList.svelte";
  import Text from "./Text.svelte";
  import Waiting from "./Waiting.svelte";

  let { q, kind }: { q: string; kind: Kind } = $props();

  $effect(() => search(q, kind));
  $effect(() => {
    if (kind === "songs") searchFiles(q);
  });

  const own = $derived(kind === "songs" ? songsOf(files.answer?.names ?? []) : []);
  // Own files are above. They come first, or what was found would be pushed down.
  const isWaiting = $derived(found.isOpen || (kind === "songs" && files.isOpen));
  const cards = $derived(found.answer?.cards ?? []);
  const songs = $derived(cards.map((card) => card.track).filter((song): song is Track => !!song));
  const count = $derived(kind === "songs" ? songs.length : cards.length);
</script>

<h1 class="unseen">Arama: {q}</h1>
<nav aria-label="Ne aransın">
  {#each Object.entries(KINDS) as [name, label] (name)}
    <a
      class={["pill", name === kind && "on"]}
      href={hrefOf("explore", name === "songs" ? { q } : { q, kind: name })}
      aria-current={name === kind ? "true" : undefined}>{label}</a
    >
  {/each}
</nav>

{#if own.length}
  <h2>Kendi dosyaların</h2>
  <SongList songs={own} />
  <h2>YouTube Music</h2>
{:else if files.failure && kind === "songs"}
  <p class="mute">Kendi dosyaların aranamadı: <Text text={files.failure} /></p>
{/if}

<p class="mute" role="status">
  {#if isWaiting}Aranıyor{:else if found.answer && count}{count} sonuç{/if}
</p>
{#if isWaiting}
  <Waiting of={kind === "songs" ? "songs" : "cards"} count={8} />
{:else if found.failure !== null}
  <Failure text={found.failure} onretry={() => found.again()} />
{:else if !count}
  <p dir="auto">“{q}” için bir şey bulunamadı. Daha kısa ya da başka bir ad dene.</p>
{:else if kind === "songs"}
  <SongList {songs} />
{:else}
  <CardGrid {cards} />
{/if}

<style>
  nav {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 10px;
  }

  h2 {
    margin-top: 14px;
  }

  p {
    overflow-wrap: anywhere;
  }
</style>
