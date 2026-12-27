<script lang="ts">
  import { live } from "../lib/live.svelte";
  import { inLines } from "../lib/shorten";
  import type { PlayerState } from "../lib/types";
  import Cover from "../parts/Cover.svelte";

  const STATES: Partial<Record<PlayerState, string>> = {
    preparing: "Hazırlanıyor",
    paused: "Duraklatıldı",
    reconnecting: "Ses kanalına yeniden bağlanıyor",
  };

  const player = $derived(live.player);
  const track = $derived(player?.current?.track);
</script>

{#if track}
  <div class="room">
    <div class="song">
      <div class="cover"><Cover src={track.thumbnail} /></div>
      <div class="words">
        <h1 dir="auto" title={track.title} aria-label={track.title} {@attach inLines(track.title, 3)}
        ></h1>
        <p class="artist" dir="auto">{track.artist}</p>
        <p class="mute">{(player && STATES[player.state]) ?? ""}</p>
      </div>
    </div>
  </div>
{:else if player?.waiting}
  <h1>Çalma durdu</h1>
  <p class="hint">Kuyrukta {player.waiting} şarkı bekliyor. Oynat düğmesi yeniden başlatır.</p>
{:else if player}
  <h1>Hiçbir şey çalmıyor</h1>
  <p class="hint">Şarkı ekleyince çalmaya başlar.</p>
{/if}

<style>
  .room {
    container-type: inline-size;
  }

  .song {
    display: grid;
    grid-template-columns: min(340px, 48%) minmax(0, 1fr);
    gap: 28px;
    align-items: end;
  }

  .song h1 {
    font-size: var(--title);
    line-height: 1.02;
    letter-spacing: -0.02em;
  }

  /* A narrow window with the queue beside it. */
  @container (max-width: 600px) {
    .song h1 {
      font-size: 36px;
    }
  }

  .artist {
    margin-top: 6px;
    overflow-wrap: anywhere;
    font-size: 20px;
  }

  .hint {
    margin-top: 6px;
    color: var(--mute);
  }

  @media (max-width: 759px) {
    .song {
      grid-template-columns: minmax(0, 1fr);
      gap: 14px;
    }

    /* The queue below has to be in sight too. */
    .cover {
      --cover-shape: 1.25;
    }

    .artist {
      font-size: var(--sub);
    }
  }
</style>
