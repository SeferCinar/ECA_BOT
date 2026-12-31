<script lang="ts">
  import { positionAt } from "../lib/clock";
  import { act } from "../lib/act";
  import { focusPage } from "../lib/focus";
  import { lengthOf } from "../lib/format";
  import { live } from "../lib/live.svelte";
  import { now } from "../lib/now.svelte";
  import { route } from "../lib/route.svelte";
  import { screen } from "../lib/screen.svelte";
  import Controls from "./Controls.svelte";
  import Cover from "./Cover.svelte";
  import Dialog from "./Dialog.svelte";
  import Icon from "./Icon.svelte";
  import Jobs from "./Jobs.svelte";
  import NowSteps from "./NowSteps.svelte";
  import PlayButton from "./PlayButton.svelte";
  import Seek from "./Seek.svelte";
  import Sound from "./Sound.svelte";
  import Tuning from "./Tuning.svelte";
  import Voice from "./Voice.svelte";

  const player = $derived(live.player);
  const track = $derived(player?.current?.track);
  const time = $derived.by(() => {
    if (!player || !track) return "";
    const position = lengthOf(positionAt(player, live.receivedAt, now.moment));
    return track.duration === null ? position : `${position} / ${lengthOf(track.duration)}`;
  });
  let isOpen = $state(false);
  // Else it would come back when a window gets narrow again, or a phone is turned.
  $effect(() => {
    if (screen.isPhone || !isOpen) return;
    isOpen = false;
    // It is gone already, and so is the button that opened it.
    if (document.activeElement === document.body) focusPage();
  });
  // A link in it leads to another page.
  $effect(() => {
    void route.visit;
    isOpen = false;
  });
</script>

{#snippet song(details: string)}
  <span class="cover"><Cover src={track?.thumbnail ?? ""} /></span>
  <span class="words">
    <b class="line" dir="auto">{track?.title ?? "Hiçbir şey çalmıyor"}</b>
    <span class="line mute digits" dir="auto">{details}</span>
  </span>
{/snippet}

<section class="bar" aria-label="Çalar">
  {#if screen.isPhone}
    <button
      class="song"
      aria-label="Çaları aç, {track?.title ?? 'hiçbir şey çalmıyor'}"
      aria-haspopup="dialog"
      onclick={() => (isOpen = true)}
    >
      {@render song(time)}
    </button>
    <div class="few">
      <PlayButton />
      <button
        class="icon"
        aria-label="Geç"
        title="Geç"
        disabled={!track}
        onclick={() => act("skip")}
      >
        <Icon name="next" />
      </button>
    </div>
  {:else}
    <div class="song">{@render song(track?.artist ?? "")}</div>
    <div class="middle">
      <Controls />
      <Seek />
    </div>
    <Sound />
  {/if}
</section>

{#if screen.isPhone}
  <Dialog bind:open={isOpen} label="Çalar" isSheet>
    <div class="all">
      <div class="song">{@render song(track?.artist ?? "")}</div>
      <Seek />
      <Controls />
      <Sound />
      <Tuning />
      <Voice />
      <NowSteps />
      <Jobs />
      <button class="quiet" onclick={() => (isOpen = false)}>Kapat</button>
    </div>
  </Dialog>
{/if}

<style>
  .bar {
    display: grid;
    grid-area: bar;
    grid-template-columns: minmax(0, 290px) minmax(0, 1fr) minmax(0, 290px);
    gap: 24px;
    align-items: center;
    box-sizing: content-box;
    height: var(--bar);
    padding: 0 calc(var(--edge) + env(safe-area-inset-right)) env(safe-area-inset-bottom)
      calc(var(--edge) + env(safe-area-inset-left));
    background: var(--veil);
  }

  .song {
    display: flex;
    gap: var(--gap);
    align-items: center;
    min-width: 0;
    text-align: start;
  }

  .cover {
    flex: none;
    width: 54px;
  }

  .words {
    flex: 1;
    min-width: 0;
  }

  .middle {
    min-width: 0;
  }

  .middle :global(.seek) {
    margin-top: -8px;
  }

  .few {
    display: flex;
    gap: 6px;
    align-items: center;
  }

  .all {
    display: grid;
    gap: 14px;
  }

  .all :global(.sound) {
    justify-content: space-between;
  }

  .all .quiet {
    justify-self: center;
  }

  @media (max-width: 62.4375em) {
    .bar {
      grid-template-columns: minmax(0, 1fr) minmax(0, 1.5fr) minmax(0, 1fr);
      gap: 16px;
    }
  }

  @media (max-width: 47.4375em) {
    .bar {
      grid-template-columns: minmax(0, 1fr) auto;
      gap: var(--gap);
      padding-bottom: 0; /* the tabs are below it */
    }

    .cover {
      width: 44px;
    }
  }
</style>
