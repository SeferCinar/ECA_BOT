<script lang="ts">
  import { lengthOf } from "../lib/format";
  import { addSong, songEntries } from "../lib/songs";
  import type { Track } from "../lib/types";
  import Cover from "./Cover.svelte";
  import Icon from "./Icon.svelte";
  import Menu from "./Menu.svelte";

  /** A song that can be queued: with one click anywhere on it. For the inside of an <li>. */
  let { track }: { track: Track } = $props();

  let isAdding = $state(false);

  async function add(event: MouseEvent) {
    if (isAdding || event.detail > 1) return; // a double click means it once
    isAdding = true;
    await addSong(track);
    isAdding = false;
  }
</script>

<button class={["song", isAdding && "adding"]} title={track.title} onclick={add}>
  <span class="cover"><Cover src={track.thumbnail} lazy /></span>
  <span class="words">
    <b class="line" dir="auto">{track.title}</b>
    {#if track.artist}<span class="line mute" dir="auto">{track.artist}</span>{/if}
  </span>
  {#if track.duration !== null}
    <span class="mute digits">{lengthOf(track.duration)}</span>
  {/if}
  <span class="unseen">Kuyruğa ekle</span>
  <span class="add"><Icon name="add" /></span>
</button>
<Menu label={track.title} entries={() => songEntries(track)} />

<style>
  .song {
    display: flex;
    flex: 1;
    gap: var(--gap);
    align-items: center;
    min-width: 0;
    height: 100%;
    padding: 0 8px;
    border-radius: 10px;
    text-align: start;
  }

  .song:focus-visible {
    outline-offset: -2px; /* the row cuts off what is outside of it */
  }

  .adding {
    opacity: 0.6;
  }

  .cover {
    flex: none;
    width: 40px;
  }

  .words {
    flex: 1;
    min-width: 0;
  }

  b {
    font-weight: 600;
  }

  .add {
    color: var(--mute);
  }

  @media (hover: hover) {
    .song:hover {
      background: var(--veil);
    }

    .song:hover .add {
      color: var(--ink);
    }
  }
</style>
