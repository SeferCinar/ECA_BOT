<script lang="ts">
  import { tick, untrack, type Component } from "svelte";
  import { upload } from "./lib/cookies.svelte";
  import { landing } from "./lib/focus";
  import { titleOf } from "./lib/format";
  import { live } from "./lib/live.svelte";
  import { openMarks } from "./lib/marks.svelte";
  import { runClock } from "./lib/now.svelte";
  import { nameNow } from "./lib/open";
  import { pressOnce } from "./lib/press";
  import { route, type Page } from "./lib/route.svelte";
  import { screen } from "./lib/screen.svelte";
  import Blocks from "./pages/Blocks.svelte";
  import Collection from "./pages/Collection.svelte";
  import Explore from "./pages/Explore.svelte";
  import Favorites from "./pages/Favorites.svelte";
  import History from "./pages/History.svelte";
  import Logs from "./pages/Logs.svelte";
  import More from "./pages/More.svelte";
  import Play from "./pages/Play.svelte";
  import Playlist from "./pages/Playlist.svelte";
  import Playlists from "./pages/Playlists.svelte";
  import Settings from "./pages/Settings.svelte";
  import Stats from "./pages/Stats.svelte";
  import Alerts from "./parts/Alerts.svelte";
  import Asks from "./parts/Asks.svelte";
  import Backdrop from "./parts/Backdrop.svelte";
  import { dialogs } from "./parts/Dialog.svelte";
  import GuildPicker from "./parts/GuildPicker.svelte";
  import Jobs from "./parts/Jobs.svelte";
  import Nav from "./parts/Nav.svelte";
  import PlayerBar from "./parts/PlayerBar.svelte";
  import Queue from "./parts/Queue.svelte";
  import SearchBox from "./parts/SearchBox.svelte";
  import Toasts from "./parts/Toasts.svelte";

  const pages: Record<Page, Component> = {
    play: Play,
    explore: Explore,
    collection: Collection,
    playlists: Playlists,
    playlist: Playlist,
    favorites: Favorites,
    blocks: Blocks,
    history: History,
    stats: Stats,
    logs: Logs,
    settings: Settings,
    more: More,
  };

  runClock();
  $effect(() => upload.look()); // whatever page is open
  $effect(openMarks);

  const Open = $derived(pages[route.page]);
  const name = $derived(nameNow());
  const hasGuild = $derived(live.guild !== "0");
  let main: HTMLElement;

  // A page that is opened begins at its top, one that "back" leads to where it was left.
  const places = new Map<number, { top: number; link: string | null }>();
  let shown = untrack(() => route.entry);
  let arrived = untrack(() => route.entry);
  $effect.pre(() => {
    const { entry } = route;
    if (entry !== shown) {
      const link = document.activeElement?.closest("main a")?.getAttribute("href") ?? null;
      places.set(shown, { top: main.scrollTop, link }); // before it is taken away
    }
    shown = entry;
  });
  $effect(() => {
    void route.visit; // the same page can be about something else by now
    const { entry } = route;
    const place = places.get(entry);
    main.scrollTop = place?.top ?? 0;
    places.delete(entry);
    if (entry === arrived) return;
    arrived = entry;
    // Later, as dialogs that end with the page give the focus back first.
    void tick().then(() => land(place?.link));
  });

  function land(link: string | null | undefined) {
    const target = landing(document.activeElement, main, link);
    if (!target) return;
    main.blur(); // else nothing is told if it had the focus already
    target.focus({ preventScroll: true });
  }

  function skip(event: MouseEvent) {
    event.preventDefault(); // the address says which page is open
    main.focus();
  }
</script>

<svelte:window onkeydown={pressOnce} />

<svelte:head>
  <title>{titleOf(name, live.player?.current?.track.title)}</title>
</svelte:head>

<Backdrop src={live.player?.current?.track.thumbnail ?? ""} />

<a class="pill on skip" href="#content" onclick={skip}>İçeriğe geç</a>
<div class="app">
  <Nav />
  <header>
    <div class="top">
      {#if hasGuild}<SearchBox />{/if}
      <GuildPicker />
    </div>
    <Alerts />
  </header>
  <main bind:this={main} id="content" tabindex="-1" aria-label={name}>
    {#if hasGuild}
      {#key live.guild}
        <Open />
        {#if !screen.isWide && route.page === "play"}
          <Queue />
          {#if !screen.isPhone}<Jobs />{/if}
        {/if}
      {/key}
    {:else if live.boot && (route.page === "logs" || route.page === "settings")}
      <!-- They tell why there is no server, and the cookies are for all. -->
      <Open />
    {:else if live.boot && live.discord}
      <h1>Bot hiçbir sunucuda değil</h1>
      <p>Botu Discord sunucuna davet et, panel kendiliğinden açılır.</p>
    {:else if live.boot}
      <h1>Discord'a bağlanılamadı</h1>
      <p>Bot denemeyi sürdürüyor, bağlanınca panel kendiliğinden açılır.</p>
    {:else if live.status === "connecting"}
      <p>Bota bağlanılıyor.</p>
    {/if}
  </main>
  {#if hasGuild}
    {#if screen.isWide}
      <aside>
        <div class="queue">{#key live.guild}<Queue />{/key}</div>
        <Jobs />
      </aside>
    {/if}
    <PlayerBar />
  {/if}
</div>
<Asks />
<!-- An open dialog has them itself, only there they can be seen and closed. -->
{#if !dialogs.areOpen}<Toasts />{/if}

<style>
  .app {
    display: grid;
    grid-template:
      "nav top side" auto
      "nav main side" minmax(0, 1fr)
      "bar bar bar" auto / calc(10.5rem + env(safe-area-inset-left)) minmax(0, 1fr) auto;
    height: 100%;
  }

  /* Only for the keyboard. */
  .skip {
    position: fixed;
    top: calc(12px + env(safe-area-inset-top));
    left: calc(12px + env(safe-area-inset-left));
    z-index: 3;
  }

  .skip:not(:focus) {
    clip-path: inset(50%);
  }

  /* Else what is only for screen readers would not move along, and make the window longer. */
  main,
  .queue {
    position: relative;
  }

  /* What is at the edge of a phone that lies on its side is not under its camera. */
  header,
  main {
    padding-right: calc(var(--edge) + env(safe-area-inset-right));
  }

  header {
    grid-area: top;
    padding-top: calc(18px + env(safe-area-inset-top));
    padding-left: var(--edge);
  }

  .top {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
  }

  main {
    grid-area: main;
    padding-top: 16px;
    padding-bottom: 24px;
    padding-left: var(--edge);
    overflow: hidden auto;
    outline: none;
    overscroll-behavior: contain;
  }

  main p {
    margin-top: 6px;
    color: var(--mute);
  }

  aside {
    display: flex;
    grid-area: side;
    flex-direction: column;
    width: calc(20.375rem + env(safe-area-inset-right));
    padding-right: env(safe-area-inset-right);
    background: var(--veil);
  }

  .queue {
    flex: 1;
    min-height: 0;
    padding-inline: 18px;
    overflow: hidden auto;
    overscroll-behavior: contain;
  }

  /* In sight also if the queue is long. */
  aside :global(.jobs) {
    flex: none;
    max-height: 40%;
    padding: 12px 18px 14px;
    overflow: hidden auto;
    border-top: 1px solid var(--track);
  }

  @media (max-width: 47.4375em) {
    .app {
      grid-template:
        "top" auto
        "main" minmax(0, 1fr)
        "bar" auto
        "nav" auto / minmax(0, 1fr);
    }

    header {
      padding-top: calc(14px + env(safe-area-inset-top));
    }

    main {
      padding-top: 12px;
    }
  }
</style>
