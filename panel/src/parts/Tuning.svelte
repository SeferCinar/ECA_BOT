<script lang="ts">
  import { act } from "../lib/act";
  import { live } from "../lib/live.svelte";
  import Slider from "./Slider.svelte";

  const player = $derived(live.player);
  const textOf = (seconds: number) => (seconds ? `${seconds} sn` : "kapalı");
  let held = $state<number | null>(null);
</script>

{#if player}
  <div class="tuning">
    <div class="crossfade" title="Bir şarkı biterken sonraki başlar">
      <span>Şarkı geçişi</span>
      <Slider
        label="Şarkı geçişi"
        value={player.crossfade}
        max={live.boot?.max_crossfade ?? player.crossfade}
        {textOf}
        of={live.guild}
        onrelease={(seconds) => act("crossfade", { seconds })}
        bind:held
      />
      <span class="digits">{textOf(held ?? player.crossfade)}</span>
    </div>
    <button
      class={["pill", player.normalize && "on"]}
      aria-pressed={player.normalize}
      title="Bütün şarkılar aynı yükseklikte çalar"
      onclick={() => act("normalize", { on: !player.normalize })}>Ses eşitleme</button
    >
  </div>
{/if}

<style>
  .tuning {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 20px;
    align-items: center;
    font-size: var(--small);
  }

  .crossfade {
    display: grid;
    grid-template-columns: auto 110px 44px;
    gap: 10px;
    align-items: center;
  }
</style>
