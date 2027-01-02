<script lang="ts">
  import { isResting, playOrPause } from "../lib/act";
  import { live } from "../lib/live.svelte";
  import Icon from "./Icon.svelte";

  const isIdle = $derived((live.player?.state ?? "idle") === "idle");
  const plays = $derived(isResting());
  const label = $derived(plays ? "Oynat" : "Duraklat");
</script>

<button
  class="icon full play"
  aria-label={label}
  title={label}
  disabled={isIdle && !live.player?.waiting}
  onclick={playOrPause}
>
  <Icon name={plays ? "play" : "pause"} size={24} />
</button>

<style>
  .play {
    width: 44px;
    height: 44px;
  }
</style>
