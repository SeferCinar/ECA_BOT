<script lang="ts">
  import { asks } from "../lib/asks.svelte";
  import { copyNameOf, opened } from "../lib/lists.svelte";
  import { playList } from "../lib/songs";
  import type { Playlist, PlaylistSongs } from "../lib/types";

  interface Props {
    list: Playlist;
    /** Null as long as its songs are not known. */
    content: PlaylistSongs | null;
  }

  /** The name of the open list and what can be done with it as a whole. */
  let { list, content }: Props = $props();

  let isBusy = $state(false);
  const count = $derived(content?.songs.length ?? list.count);
  const isLinked = $derived(list.kind === "linked");
  // Only what surely leads to a page of the web.
  const link = $derived(list.link?.startsWith("https://") ? list.link : null);

  async function play(event: MouseEvent) {
    if (isBusy || event.detail > 1) return; // a double click means it once
    isBusy = true;
    await playList(list.name);
    isBusy = false;
  }

  // In both dialogs the name is looked up: somebody else can rename the list meanwhile. Not in
  // `list`: that ends with this part of the page when the list is deleted.

  function askName() {
    asks.rename = {
      get name() {
        return opened.name;
      },
    };
  }

  function askDrop() {
    let details = "Liste geri getirilemez.";
    if (isLinked) details = "Yalnızca buradan silinir, YouTube'daki liste yerinde kalır.";
    else if (count) details = `İçindeki ${count} şarkıyla birlikte silinir, geri getirilemez.`;
    asks.drop = {
      details,
      get name() {
        return opened.name;
      },
    };
  }

  function askCopy() {
    if (link) asks.name = { list: { title: copyNameOf(list.name), link }, way: "copy" };
  }
</script>

<h1 dir="auto">{list.name}</h1>
<p class="mute">
  {#if isLinked}
    YouTube'a bağlı{#if content?.cut}, liste daha uzun, yalnızca ilk {count} şarkısı alınır{:else if count !== null}, {count} şarkı{/if}
    {#if link}<a href={link} target="_blank" rel="noopener noreferrer">YouTube'da aç</a>{/if}
  {:else}
    {count ?? 0} şarkı
  {/if}
</p>
<div>
  <button class="pill on" disabled={isBusy || !content?.songs.length} onclick={play}>Çal</button>
  {#if isLinked && link}
    <button class="pill" onclick={askCopy}>Düzenlenebilir kopya oluştur</button>
  {/if}
  <button class="pill" onclick={askName}>Yeniden adlandır</button>
  <button class="pill" onclick={askDrop}>Sil</button>
</div>

<style>
  a {
    display: inline-flex;
    align-items: center;
    min-height: var(--touch);
    margin-left: 8px;
    color: var(--ink);
  }

  div {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin: 14px 0 10px;
  }
</style>
