<script lang="ts">
  import { act } from "../lib/act";
  import { live } from "../lib/live.svelte";
  import Icon from "./Icon.svelte";
  import Slider from "./Slider.svelte";

  const player = $derived(live.player);
  const isOn = $derived(player?.autoplay ?? false);
</script>

<div class="sound">
  <button
    class={["autoplay", !isOn && "off"]}
    aria-pressed={isOn}
    aria-label="Autoplay"
    title="Autoplay: kuyruk bitince benzer şarkılarla sürer"
    disabled={!player}
    onclick={() => act("autoplay", { on: !isOn })}
  >
    <Icon name="radio" />
    <span>Autoplay {isOn ? "açık" : "kapalı"}</span>
  </button>
  <div class="volume">
    <Icon name="volume" />
    <Slider
      label="Ses"
      value={player?.volume ?? 0}
      max={live.boot?.max_volume ?? 100}
      disabled={!player}
      of={live.guild}
      textOf={(value) => `yüzde ${value}`}
      onrelease={(level) => act("volume", { level })}
    />
  </div>
</div>

<style>
  .sound {
    display: flex;
    gap: 16px;
    align-items: center;
    justify-content: flex-end;
  }

  .autoplay {
    display: flex;
    gap: 8px;
    align-items: center;
    min-height: var(--touch);
    font-size: var(--small);
    white-space: nowrap;
  }

  .off {
    color: var(--mute);
  }

  .volume {
    display: grid;
    flex: 0 1 130px;
    grid-template-columns: auto 1fr;
    gap: 8px;
    align-items: center;
    min-width: 80px;
  }
</style>
