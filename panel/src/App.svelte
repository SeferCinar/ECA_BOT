<script lang="ts">
  import type { Component } from "svelte";
  import { live } from "./lib/live.svelte";
  import { runClock } from "./lib/now.svelte";
  import { PAGES, route, type Page } from "./lib/route.svelte";
  import { screen } from "./lib/screen.svelte";
  import More from "./pages/More.svelte";
  import Play from "./pages/Play.svelte";
  import Soon from "./pages/Soon.svelte";
  import Alerts from "./parts/Alerts.svelte";
  import Backdrop from "./parts/Backdrop.svelte";
  import { dialogs } from "./parts/Dialog.svelte";
  import GuildPicker from "./parts/GuildPicker.svelte";
  import Nav from "./parts/Nav.svelte";
  import PlayerBar from "./parts/PlayerBar.svelte";
  import Queue from "./parts/Queue.svelte";
  import Toasts from "./parts/Toasts.svelte";

  const pages: Record<Page, Component> = {
    play: Play,
    explore: Soon,
    collection: Soon,
    playlists: Soon,
    playlist: Soon,
    history: Soon,
    logs: Soon,
    settings: Soon,
    more: More,
  };

  runClock();

  const Open = $derived(pages[route.page]);
  const hasGuild = $derived(live.guild !== "0");
  let main: HTMLElement;

  $effect(() => {
    void route.query; // another page, or the same one about something else
    main.scrollTop = 0;
  });
</script>

<svelte:head>
  <title>{route.page === "play" ? "ECA-BOT" : `${PAGES[route.page]} - ECA-BOT`}</title>
</svelte:head>

<Backdrop src={live.player?.current?.track.thumbnail ?? ""} />

<div class="app">
  <Nav />
  <header>
    <GuildPicker />
    <Alerts />
  </header>
  <main bind:this={main}>
    {#if hasGuild}
      {#key live.guild}
        <Open />
        {#if !screen.isWide && route.page === "play"}<Queue />{/if}
      {/key}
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
      <aside>{#key live.guild}<Queue />{/key}</aside>
    {/if}
    <PlayerBar />
  {/if}
</div>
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
    grid-area: side;
    width: 326px;
    padding-inline: 18px;
    overflow: hidden auto;
    overscroll-behavior: contain;
    background: var(--veil);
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
