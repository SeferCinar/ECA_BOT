<script lang="ts">
  import type { Track } from "../lib/types";
  import TrackRow from "./TrackRow.svelte";

  interface Props {
    songs: Track[];
    /** One of several groups on a page: in columns, and on a phone to be pushed sideways. */
    isShelf?: boolean;
  }

  let { songs, isShelf = false }: Props = $props();
</script>

<!-- The same song can come twice, so its key is none for the list. -->
<ul class={{ shelf: isShelf }}>
  {#each songs as track, index (index)}
    <li><TrackRow {track} /></li>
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

  @media (max-width: 759px) {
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
