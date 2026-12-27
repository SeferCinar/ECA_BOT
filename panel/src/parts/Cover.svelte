<script lang="ts">
  import Icon from "./Icon.svelte";

  /** Fills the width of what is around it, as a square, or in the shape that
   * `--cover-shape` gives as an aspect ratio. */
  let { src, lazy = false }: { src: string; lazy?: boolean } = $props();

  let broken = $state(""); // the address that did not load
</script>

<span class="cover">
  {#if src && src !== broken}
    <img
      {src}
      alt=""
      draggable="false"
      decoding="async"
      loading={lazy ? "lazy" : "eager"}
      referrerpolicy="no-referrer"
      onerror={() => (broken = src)}
    />
  {:else}
    <Icon name="note" size={24} />
  {/if}
</span>

<style>
  .cover {
    display: grid;
    flex: none;
    place-items: center;
    width: 100%;
    aspect-ratio: var(--cover-shape, 1);
    overflow: hidden;
    border-radius: var(--corner);
    background: var(--track);
    color: var(--mute);
  }

  img {
    display: block;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
</style>
