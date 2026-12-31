<script lang="ts">
  interface Props {
    of: "songs" | "cards";
    count: number;
    /** As for SongList and CardGrid. */
    isShelf?: boolean;
  }

  /** Stands where songs or cards will be, in their size, so that nothing jumps when they come. */
  let { of, count, isShelf = false }: Props = $props();
</script>

<div class={[of, isShelf && "shelf"]} aria-hidden="true">
  {#each { length: count }, index (index)}
    <span class="one">
      <span class="cover"></span>
      <span class="words"><span></span><span></span></span>
    </span>
  {/each}
</div>

<style>
  .cover,
  .words span {
    display: block;
    border-radius: var(--corner);
    background: var(--track);
    opacity: 0.6;
  }

  .words span {
    height: 11px;
  }

  .words span + span {
    width: 55%;
    margin-top: 8px;
  }

  .songs .one {
    display: flex;
    gap: var(--gap);
    align-items: center;
    height: var(--row);
  }

  .songs .cover {
    width: 40px;
    height: 40px;
  }

  .songs .words {
    width: min(50%, 240px);
  }

  .cards {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(136px, 1fr));
    gap: 20px 16px;
    padding-top: 6px;
  }

  .cards .cover {
    aspect-ratio: 1;
  }

  .cards .words {
    display: block;
    margin: 12px 0 8px;
  }

  .songs.shelf {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 320px), 1fr));
    column-gap: 16px;
  }

  @media (max-width: 47.4375em) {
    .shelf,
    .songs.shelf {
      grid-template-columns: none;
      grid-auto-flow: column;
      margin-right: calc(-1 * var(--edge));
      overflow: hidden;
    }

    .songs.shelf {
      grid-template-rows: repeat(4, var(--row));
      grid-auto-columns: 86%;
    }

    .cards.shelf {
      grid-auto-columns: 136px;
      gap: 12px;
    }
  }
</style>
