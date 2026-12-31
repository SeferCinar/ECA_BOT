<script lang="ts">
  import { lyrics, openLyrics } from "../lib/lyrics.svelte";
  import type { Track } from "../lib/types";
  import Failure from "./Failure.svelte";
  import Text from "./Text.svelte";

  let { track }: { track: Track } = $props();

  const { key } = $derived(track); // the same song can come as another object
  $effect(() => openLyrics(key));
  const found = $derived(lyrics.of(key));
  const failure = $derived(lyrics.failureOf(key));
</script>

<section aria-labelledby="lyrics">
  <h2 id="lyrics">Sözler</h2>
  {#if failure !== null}
    <Failure text={failure} onretry={() => lyrics.again()} />
  {:else}
    <p class="mute" role="status">
      {#if !found}Sözler aranıyor{:else if "none" in found}<Text text={found.none} />{/if}
    </p>
    {#if found && "text" in found}
      <p class="text" dir="auto">{found.text}</p>
      {#if found.source}<p class="source mute">Kaynak: {found.source}</p>{/if}
    {/if}
  {/if}
</section>

<style>
  section {
    margin-top: 24px;
  }

  .text {
    max-width: 65ch;
    margin-top: 8px;
    overflow-wrap: anywhere;
    font-size: var(--sub);
    line-height: 1.6;
    white-space: pre-line;
  }

  .source {
    margin-top: 12px;
    font-size: var(--tiny);
  }
</style>
