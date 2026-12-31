<script lang="ts">
  import { live } from "../lib/live.svelte";
  import { lyrics } from "../lib/lyrics.svelte";
  import { marks, setFavorite } from "../lib/marks.svelte";
  import { hrefOf } from "../lib/route.svelte";
  import { screen } from "../lib/screen.svelte";
  import { inLines } from "../lib/shorten";
  import { songEntries } from "../lib/songs";
  import type { PlayerState } from "../lib/types";
  import Cover from "../parts/Cover.svelte";
  import Filters from "../parts/Filters.svelte";
  import Icon from "../parts/Icon.svelte";
  import Lyrics from "../parts/Lyrics.svelte";
  import Menu from "../parts/Menu.svelte";
  import NowSteps from "../parts/NowSteps.svelte";
  import Tuning from "../parts/Tuning.svelte";
  import Voice from "../parts/Voice.svelte";

  const STATES: Partial<Record<PlayerState, string>> = {
    paused: "Duraklatıldı",
    reconnecting: "Ses kanalına yeniden bağlanıyor",
  };

  const player = $derived(live.player);
  const current = $derived(player?.current);
  const track = $derived(current?.track);
  const isFavorite = $derived(!!track && marks.isFavorite(track));
</script>

{#if current && track}
  <div class="room">
    <div class="song">
      <div class="cover"><Cover src={track.thumbnail} /></div>
      <div class="words">
        <h1 dir="auto" title={track.title} aria-label={track.title} {@attach inLines(track.title, 3)}
        ></h1>
        <div class="about">
          <div>
            <p class="artist" dir="auto">{track.artist}</p>
            <p class="mute">{(player && STATES[player.state]) ?? ""}</p>
          </div>
          <div class="buttons">
            <button
              class={["pill", lyrics.isOpen && "on"]}
              aria-expanded={lyrics.isOpen}
              onclick={() => lyrics.toggle()}>Sözler</button
            >
            <button
              class="icon"
              aria-label="Ortak favori"
              aria-pressed={isFavorite}
              title={isFavorite ? "Favorilerden çıkar" : "Favorilere ekle"}
              onclick={() => setFavorite(track, !isFavorite)}
            >
              <Icon name={isFavorite ? "heart" : "heartEmpty"} />
            </button>
            <Menu label={track.title} entries={() => songEntries(track, current)} />
          </div>
        </div>
        <Filters />
      </div>
    </div>
  </div>
{:else if player?.waiting}
  <h1>Çalma durdu</h1>
  <p class="hint">
    Kuyrukta {player.waiting} şarkı bekliyor.
    {player.connected ? "Oynat düğmesi yeniden başlatır." : "Bot bir ses kanalına gelince çalar."}
  </p>
{:else if player}
  <h1>Hiçbir şey çalmıyor</h1>
  <p class="hint">
    Yukarıya bir şarkı adı yaz ya da link yapıştır, eklediğin şarkı çalmaya başlar. Aklında bir şey
    yoksa Keşfet'e bak.
  </p>
  <a class="pill explore" href={hrefOf("explore")}>Keşfet'i aç</a>
{/if}

<!-- On a phone the queue has to be in sight, so all this is behind the player bar, except for
     what keeps the bot silent. -->
{#if player && (!screen.isPhone || !player.connected)}
  <div class="calm">
    {#if !screen.isPhone}<Tuning />{/if}
    <Voice />
  </div>
{/if}
{#if track && lyrics.isOpen}<Lyrics {track} />{/if}
<NowSteps isShort={screen.isPhone} />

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
  @container (max-width: 37.5rem) {
    .song h1 {
      font-size: 2.25rem;
    }
  }

  .about {
    display: flex;
    gap: var(--gap);
    align-items: start;
    justify-content: space-between;
    margin: 6px 0 14px;
  }

  .buttons {
    display: flex;
    align-items: center;
    flex: none;
  }

  .artist {
    display: -webkit-box;
    overflow: hidden;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    overflow-wrap: anywhere;
    font-size: 1.25rem;
  }

  .hint {
    margin-top: 6px;
    color: var(--mute);
  }

  .explore {
    margin-top: 14px;
  }

  .calm {
    display: flex;
    flex-wrap: wrap;
    gap: 14px 32px;
    align-items: center;
    margin-top: 24px;
  }

  @media (max-width: 47.4375em) {
    .calm {
      margin-top: 14px;
    }

    .about {
      margin-bottom: 8px;
    }

    .song {
      grid-template-columns: minmax(0, 1fr);
      gap: 14px;
    }

    /* The queue below has to be in sight too. */
    .cover {
      --cover-shape: 1.25;
      max-width: 62dvh; /* in a low window, also a zoomed one, more than the cover is seen */
    }

    .artist {
      font-size: var(--sub);
    }
  }
</style>
