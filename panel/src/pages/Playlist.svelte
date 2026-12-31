<script lang="ts">
  import {
    endQuestions,
    knownList,
    openAgain,
    opened,
    openList,
    openLists,
    songs,
    watchList,
  } from "../lib/lists.svelte";
  import { hrefOf, route } from "../lib/route.svelte";
  import AddField from "../parts/AddField.svelte";
  import Failure from "../parts/Failure.svelte";
  import ListHead from "../parts/ListHead.svelte";
  import ListSongs from "../parts/ListSongs.svelte";
  import SongList from "../parts/SongList.svelte";
  import Waiting from "../parts/Waiting.svelte";

  const wanted = $derived(route.query.get("name") ?? "");
  $effect(watchList);
  $effect(() => openList(wanted));

  const content = $derived(songs.answer);
  const name = $derived(opened.name);
  // Before its songs are there, and if YouTube does not give them, what the page of all lists has
  // tells what kind of list it is. It can be deleted then too. And it tells if a list that was
  // deleted is there again.
  const known = $derived(knownList(name));
  const list = $derived(content ?? known);
  const waiting = $derived(
    known?.kind === "linked" ? "Şarkılar YouTube'dan geliyor." : "Şarkılar yükleniyor.",
  );
  $effect(() => {
    if (songs.failure !== null || opened.isGone) openLists();
  });
  $effect(endQuestions);
</script>

<p class="unseen" role="status">
  {#if opened.isGone}{:else if content}Liste yüklendi{:else if songs.isOpen}{waiting}{/if}
</p>
{#if opened.isGone}
  <h1>Liste silindi</h1>
  <p class="mute">“<bdi>{name}</bdi>” artık yok.</p>
{:else}
  {#if list}
    <ListHead {list} {content} />
  {:else}
    <h1 dir="auto">{songs.failure === null ? name : "Liste açılamadı"}</h1>
  {/if}

  {#if songs.failure !== null}
    <Failure text={songs.failure} onretry={openAgain} />
  {:else if !content}
    <p class="mute" aria-hidden="true">{waiting}</p>
    <Waiting of="songs" count={8} />
  {:else if content.kind === "linked"}
    <SongList songs={content.songs} />
  {:else}
    {#key route.entry}
      <AddField list={name} />
      <ListSongs list={name} songs={content.songs} />
    {/key}
  {/if}
{/if}
{#if opened.isGone || songs.failure !== null}
  <a class="pill" href={hrefOf("playlists")}>Bütün listeler</a>
{/if}

<style>
  p {
    margin: 6px 0;
    overflow-wrap: anywhere;
  }

  .pill {
    margin-top: 10px;
  }
</style>
