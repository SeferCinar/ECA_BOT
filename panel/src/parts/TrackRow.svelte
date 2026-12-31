<script lang="ts">
  import { lengthOf, personOf } from "../lib/format";
  import { addSong, songEntries } from "../lib/songs";
  import type { Note, Track } from "../lib/types";
  import Cover from "./Cover.svelte";
  import Icon from "./Icon.svelte";
  import Menu, { type MenuEntry } from "./Menu.svelte";

  interface Props {
    track: Track;
    note?: Note;
    /** Of the menu, if there is more to do than with any song. */
    entries?: () => MenuEntry[];
  }

  /** A song that can be queued: with one click anywhere on it. For the inside of an <li>. */
  let { track, note, entries = () => songEntries(track) }: Props = $props();

  const person = $derived(note?.who ? personOf(note.who) : "");
  let isAdding = $state(false);

  async function add(event: MouseEvent) {
    if (isAdding || event.detail > 1) return; // a double click means it once
    isAdding = true;
    await addSong(track);
    isAdding = false;
  }
</script>

<button class={["song", isAdding && "adding", note && "noted"]} title={track.title} onclick={add}>
  <span class="cover"><Cover src={track.thumbnail} lazy /></span>
  <span class="words">
    <b class="line" dir="auto">{track.title}</b>
    {#if track.artist}<span class="line mute" dir="auto">{track.artist}</span>{/if}
  </span>
  {#if note}
    <span class="note mute">
      <span class="line digits">{note.when}</span>
      {#if person === null}<span class="line">autoplay</span>
      {:else if person}<span class="line">ekleyen <bdi>{person}</bdi></span>{/if}
    </span>
  {/if}
  {#if track.duration !== null}
    <span class="mute digits">{lengthOf(track.duration)}</span>
  {/if}
  <span class="unseen">Kuyruğa ekle</span>
  <span class="add"><Icon name="add" /></span>
</button>
<Menu label={track.title} {entries} />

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

  .note {
    flex: none;
    width: 9.375rem;
  }

  .add {
    color: var(--mute);
  }

  /* There is no place beside the title: the note is a third line. */
  @media (max-width: 47.4375em) {
    .noted {
      display: grid;
      grid-template-columns: 40px minmax(0, 1fr) auto auto;
      row-gap: 0;
      align-content: center;
    }

    .noted > * {
      grid-row: 1 / 3;
    }

    .noted > .words,
    .noted > .digits {
      grid-row: 1;
    }

    .noted > .note {
      display: flex;
      grid-row: 2;
      grid-column: 2 / 4;
      gap: 8px;
      width: auto;
    }

    .note .digits {
      flex: none;
    }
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
