<script lang="ts">
  import { act } from "../lib/act";
  import { live } from "../lib/live.svelte";
  import Icon from "./Icon.svelte";

  const now = $derived(live.player?.state ?? "idle");
  const isResting = $derived(now === "idle" || now === "paused");
  const label = $derived(isResting ? "Oynat" : "Duraklat");
</script>

<button
  class="icon play"
  aria-label={label}
  title={label}
  disabled={now === "idle" && !live.player?.waiting}
  onclick={() => act(isResting ? "resume" : "pause")}
>
  <Icon name={isResting ? "play" : "pause"} size={24} />
</button>

<style>
  .play {
    width: 44px;
    height: 44px;
    background: var(--ink);
    color: var(--bg);
  }
</style>
