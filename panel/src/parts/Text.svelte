<script lang="ts">
  import { pieces } from "../lib/markup";

  /** A text of the bot: with **bold** and `code`, all else is shown as it is. Titles and names
   * are no such texts, they go into the page directly. */
  let { text }: { text: string } = $props();
</script>

{#each pieces(text) as piece, index (index)}{#if piece.code}<code>{piece.text}</code
    >{:else if piece.bold}<strong>{piece.text}</strong>{:else}{piece.text}{/if}{/each}

<style>
  code {
    font: inherit;
    font-weight: 600;
  }
</style>
