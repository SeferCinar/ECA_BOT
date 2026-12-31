<script lang="ts">
  import type { Note, Track } from "../lib/types";
  import TrackRow from "./TrackRow.svelte";

  interface Props {
    songs: Track[];
    /** One of several groups on a page: in columns, and on a phone to be pushed sideways. */
    isShelf?: boolean;
    /** One for each song. Then every song comes only once. */
    notes?: Note[];
  }

  let { songs, isShelf = false, notes }: Props = $props();
</script>

<!-- Mostly the same song can come twice, so its key is none for the list. -->
<ul class={{ shelf: isShelf }}>
  {#each songs as track, index (notes ? track.key : index)}
    <li><TrackRow {track} note={notes?.[index]} /></li>
  {/each}
</ul>

<style>
  ul {
    margin-inline: -8px;
  }

  li {
    display: flex;
    gap: 4px;
    align-items: center;
    min-width: 0;
    height: var(--row);
    /* Rows that are not on the screen cost nothing, but can still be found and read out. */
    content-visibility: auto;
    contain-intrinsic-height: var(--row);
  }

  .shelf {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 320px), 1fr));
    column-gap: 16px;
  }

  @media (max-width: 47.4375em) {
    .shelf {
      grid-template-rows: repeat(4, var(--row));
      grid-template-columns: none;
      grid-auto-columns: 86%;
      grid-auto-flow: column;
      margin-inline: calc(-1 * var(--edge));
      padding-inline: calc(var(--edge) - 8px);
      overflow-x: auto;
      scrollbar-width: none;
    }
  }
</style>
