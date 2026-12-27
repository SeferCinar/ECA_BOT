<script lang="ts">
  import Text from "./Text.svelte";

  /** In place of something that could not be loaded. */
  let { text, onretry }: { text: string; onretry: () => void } = $props();
</script>

<div role="alert">
  <p><Text {text} /></p>
  <button class="pill" onclick={onretry}>Yeniden dene</button>
</div>

<style>
  div {
    display: grid;
    gap: var(--gap);
    justify-items: start;
    padding: 8px 0;
  }

  p {
    overflow-wrap: anywhere;
  }
</style>
