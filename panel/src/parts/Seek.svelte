<script lang="ts">
  import { act } from "../lib/act";
  import { positionAt } from "../lib/clock";
  import { lengthOf, lengthSaid } from "../lib/format";
  import { live } from "../lib/live.svelte";
  import { now } from "../lib/now.svelte";
  import Slider from "./Slider.svelte";

  const player = $derived(live.player);
  const length = $derived(player?.current?.track.duration ?? null);
  const position = $derived(player ? positionAt(player, live.receivedAt, now.moment) : 0);
  const canSeek = $derived(
    length !== null && (player?.state === "playing" || player?.state === "paused"),
  );
  let held = $state<number | null>(null);

  // The bot refuses the very end.
  const seek = (to: number) => act("seek", { to: String(Math.min(to, length! - 1)) });
</script>

<div class="seek digits">
  <span>{player?.current ? lengthOf(held ?? position) : ""}</span>
  <Slider
    label="Şarkıdaki yer"
    value={Math.floor(position)}
    max={length ?? 0}
    disabled={!canSeek}
    textOf={lengthSaid}
    of={player?.current?.id}
    isRunning
    onrelease={seek}
    bind:held
  />
  <span>{length === null ? "" : lengthOf(length)}</span>
</div>

<style>
  .seek {
    display: grid;
    grid-template-columns: minmax(34px, auto) 1fr minmax(34px, auto);
    gap: 10px;
    align-items: center;
    color: var(--mute);
    font-size: var(--tiny);
  }

  span:first-child {
    text-align: right;
  }
</style>
