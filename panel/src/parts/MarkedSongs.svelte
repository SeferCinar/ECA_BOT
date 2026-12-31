<script lang="ts">
  import { tick, type Snippet } from "svelte";
  import { focusPage } from "../lib/focus";
  import type { favorites } from "../lib/marks.svelte";
  import Failure from "./Failure.svelte";
  import SongList from "./SongList.svelte";
  import Waiting from "./Waiting.svelte";

  /** The page of one of the lists in lib/marks.svelte.ts. `empty`: what to do if it has no song. */
  let { of, empty }: { of: typeof favorites; empty: Snippet } = $props();

  const songs = $derived(of.shown);
  const failure = $derived(of.question.failure);

  // A song that is taken out of the list goes away together with its menu, which had the focus.
  let count = 0;
  $effect(() => {
    const now = songs?.length ?? 0;
    if (now < count) void tick().then(() => document.activeElement === document.body && focusPage());
    count = now;
  });
</script>

<p class="unseen" role="status">
  {#if failure !== null}{:else if !songs}Yükleniyor{:else}{songs.length} şarkı{/if}
</p>
{#if failure !== null}
  <Failure text={failure} onretry={() => of.question.again()} />
{:else if !songs}
  <Waiting of="songs" count={8} />
{:else if songs.length}
  <SongList {songs} />
{:else}
  <p class="mute">{@render empty()}</p>
{/if}

<style>
  .mute {
    margin-top: 6px;
  }
</style>
