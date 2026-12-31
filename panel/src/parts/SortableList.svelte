<script lang="ts" generics="T extends { id: string }">
  import { untrack, type Snippet } from "svelte";
  import type { Sorting } from "../lib/sorting.svelte";

  interface Props {
    sorting: Sorting<T>;
    /** The inside of a row. A finger can drag it by a `Grip` in it. */
    row: Snippet<[item: T, index: number]>;
    /** Instead of the list while there is nothing in it. */
    empty?: Snippet;
  }

  let { sorting, row, empty }: Props = $props();
  const drag = $derived(sorting.drag);

  $effect(() => () => drag.cancel());

  $effect(() => {
    void sorting.options.list();
    untrack(() => sorting.arrived());
  });
</script>

{#if sorting.shown.length}
  <!-- role: without the numbers Safari does not take it for a list. -->
  <!-- svelte-ignore a11y_no_redundant_roles -->
  <ol bind:this={sorting.element} class={{ dragging: drag.isActive }} role="list">
    {#each sorting.shown as item, index (item.id)}
      <li
        class={{ lifted: index === drag.from }}
        style:transform={drag.transformOf(index)}
        onpointerdown={(event) => drag.press(event, item.id)}
      >
        {@render row(item, index)}
      </li>
    {/each}
  </ol>
{:else}
  {@render empty?.()}
{/if}
<p class="unseen" role="status">{sorting.told}</p>

<style>
  li {
    display: flex;
    gap: var(--gap);
    align-items: center;
    height: var(--row);
    margin-inline: -8px;
    padding-inline: 8px 0;
    border-radius: 10px;
    user-select: none;
    /* Rows that are not on the screen cost nothing, but can still be found and read out. */
    content-visibility: auto;
    contain-intrinsic-height: var(--row);
  }

  .dragging {
    cursor: grabbing;
  }

  .dragging li {
    transition: transform 120ms;
  }

  .dragging .lifted {
    position: relative;
    z-index: 1;
    background: var(--bg);
    content-visibility: visible;
    transition: none;
  }

  @media (max-width: 47.4375em) {
    li {
      gap: 10px;
    }
  }

  @media (prefers-reduced-motion: reduce) {
    .dragging li {
      transition: none;
    }
  }
</style>
