<script lang="ts">
  import { act } from "../lib/act";
  import { live } from "../lib/live.svelte";
  import type { Loop } from "../lib/types";
  import Icon from "./Icon.svelte";
  import PlayButton from "./PlayButton.svelte";

  const LOOPS: Record<Loop, string> = { off: "kapalı", song: "bu şarkı", queue: "kuyruk" };

  const player = $derived(live.player);
  const loop = $derived(player?.loop ?? "off");
  const loopLabel = $derived(`Döngü: ${LOOPS[loop]}`);

  function changeLoop() {
    const loops = live.boot?.loops ?? [];
    act("loop", { mode: loops[(loops.indexOf(loop) + 1) % loops.length] ?? "off" });
  }
</script>

<div class="controls">
  <button
    class="icon"
    aria-label="Durdur ve kuyruğu boşalt"
    title="Durdur ve kuyruğu boşalt"
    disabled={!player?.current && !player?.waiting}
    onclick={() => act("stop")}
  >
    <Icon name="stop" size={18} />
  </button>
  <button class="icon" aria-label="Önceki" title="Önceki" onclick={() => act("previous")}>
    <Icon name="previous" />
  </button>
  <PlayButton />
  <button
    class="icon"
    aria-label="Geç"
    title="Geç"
    disabled={!player?.current}
    onclick={() => act("skip")}
  >
    <Icon name="next" />
  </button>
  <button
    class={["icon", loop === "off" && "off"]}
    aria-label={loopLabel}
    title={loopLabel}
    onclick={changeLoop}
  >
    <Icon name={loop === "song" ? "loopOne" : "loop"} />
  </button>
</div>

<style>
  .controls {
    display: flex;
    gap: 14px;
    align-items: center;
    justify-content: center;
  }

  .off {
    color: var(--mute);
  }
</style>
