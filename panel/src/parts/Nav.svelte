<script lang="ts">
  import { hrefOf, PAGES, route, type Page } from "../lib/route.svelte";
  import { screen } from "../lib/screen.svelte";

  const MENU: Page[] = ["play", "explore", "playlists", "history", "stats", "logs", "settings"];
  const TABS: Page[] = ["play", "explore", "playlists", "logs", "more"];
  // Pages without an entry of their own, and the one that leads to them.
  const PARENTS: Partial<Record<Page, Page>> = {
    collection: "explore",
    playlist: "playlists",
    favorites: "playlists",
    blocks: "playlists",
  };
  const BEHIND_MORE: Page[] = ["history", "stats", "settings"];

  const entries = $derived(screen.isPhone ? TABS : MENU);
  const open = $derived.by(() => {
    const page = PARENTS[route.page] ?? route.page;
    return screen.isPhone && BEHIND_MORE.includes(page) ? "more" : page;
  });
</script>

<nav aria-label="Sayfalar">
  {#if !screen.isPhone}<b>ECA-BOT</b>{/if}
  {#each entries as page (page)}
    <a href={hrefOf(page)} aria-current={page === open ? "page" : undefined}>{PAGES[page]}</a>
  {/each}
</nav>

<style>
  nav {
    display: flex;
    grid-area: nav;
    flex-direction: column;
    padding: calc(20px + env(safe-area-inset-top)) 12px 20px;
    padding-left: calc(12px + env(safe-area-inset-left));
    overflow-y: auto;
  }

  b {
    padding: 0 10px 18px;
    font-size: 1.1875rem;
  }

  a {
    display: flex;
    align-items: center;
    min-height: max(42px, var(--touch));
    padding: 0 10px;
    border-radius: 21px;
    color: var(--mute);
    font-weight: 500;
    text-decoration: none;
  }

  a:hover {
    color: var(--ink);
  }

  a[aria-current] {
    color: var(--ink);
    font-weight: 700;
    font-size: var(--sub);
  }

  @media (max-width: 47.4375em) {
    nav {
      display: grid;
      grid-template-columns: repeat(5, minmax(0, 1fr));
      padding: 2px 6px calc(6px + env(safe-area-inset-bottom));
      background: var(--veil);
    }

    a,
    a[aria-current] {
      justify-content: center;
      min-height: 44px;
      padding: 0;
      font-size: var(--tiny);
    }
  }
</style>
