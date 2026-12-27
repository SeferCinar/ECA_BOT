<script lang="ts">
  import Icon from "./Icon.svelte";

  /** What a row of SortableList is dragged by. A mouse takes the row anywhere, a finger needs a
   * place that does not scroll. `isAlways`: also for the mouse, as the row itself is a button. */
  let { isAlways = false }: { isAlways?: boolean } = $props();
</script>

<!-- The keyboard has the menu of the row. -->
<span class={{ always: isAlways }} data-grip aria-hidden="true"><Icon name="grip" /></span>

<style>
  span {
    display: none;
    flex: none;
    place-items: center;
    width: 32px;
    height: var(--touch);
    margin-inline: -8px -4px;
    color: var(--mute);
    touch-action: none;
  }

  .always {
    display: grid;
    cursor: grab;
  }

  @media (any-pointer: coarse) {
    span {
      display: grid;
    }
  }
</style>
