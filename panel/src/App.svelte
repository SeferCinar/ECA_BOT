<script lang="ts">
  import { untrack, type Component } from "svelte";
  import { upload } from "./lib/cookies.svelte";
  import { live } from "./lib/live.svelte";
  import { runClock } from "./lib/now.svelte";
  import { pressOnce } from "./lib/press";
  import { PAGES, route, type Page } from "./lib/route.svelte";
  import { screen } from "./lib/screen.svelte";
  import Collection from "./pages/Collection.svelte";
  import Explore from "./pages/Explore.svelte";
  import History from "./pages/History.svelte";
  import Logs from "./pages/Logs.svelte";
  import More from "./pages/More.svelte";
  import Play from "./pages/Play.svelte";
  import Playlist from "./pages/Playlist.svelte";
  import Playlists from "./pages/Playlists.svelte";
  import Settings from "./pages/Settings.svelte";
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
    history: History,
    logs: Logs,
    settings: Settings,
    more: More,
  };

  runClock();
  $effect(() => upload.look()); // whatever page is open

  const Open = $derived(pages[route.page]);
  const hasGuild = $derived(live.guild !== "0");
  let main: HTMLElement;

  // A page that is opened begins at its top, one that "back" leads to where it was left.
  const places = new Map<number, number>();
  let shown = untrack(() => route.entry);
  $effect.pre(() => {
    const { entry } = route;
    if (entry !== shown) places.set(shown, main.scrollTop); // before it is taken away
    shown = entry;
  });
  $effect(() => {
    void route.visit; // the same page can be about something else by now
    const { entry } = route;
    main.scrollTop = places.get(entry) ?? 0;
    places.delete(entry);
  });
</script>

<svelte:window onkeydown={pressOnce} />

<svelte:head>
  <title>{route.page === "play" ? "ECA-BOT" : `${PAGES[route.page]} - ECA-BOT`}</title>
</svelte:head>

<Backdrop src={live.player?.current?.track.thumbnail ?? ""} />

<div class="app">
  <Nav />
  <header>
    <div class="top">
      {#if hasGuild}<SearchBox />{/if}
      <GuildPicker />
    </div>
    <Alerts />
  </header>
  <main bind:this={main}>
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
      "bar bar bar" auto / 168px minmax(0, 1fr) auto;
    height: 100%;
  }

  header {
    grid-area: top;
    padding: 18px var(--edge) 0;
  }

  .top {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
  }

  main {
    grid-area: main;
    padding: 16px var(--edge) 24px;
    overflow: hidden auto;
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
    width: 326px;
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

  @media (max-width: 759px) {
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
