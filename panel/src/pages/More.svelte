<script lang="ts">
  import { hrefOf, PAGES, type Page } from "../lib/route.svelte";

  // What has no tab on a phone.
  const LINKS: Page[] = ["history", "stats", "settings"];
</script>

<h1>{PAGES.more}</h1>
<ul>
  {#each LINKS as page (page)}
    <li><a href={hrefOf(page)}>{PAGES[page]}</a></li>
  {/each}
</ul>

<style>
  ul {
    margin-top: 8px;
  }

  a {
    display: flex;
    align-items: center;
    min-height: 48px;
    font-size: var(--sub);
    text-decoration: none;
  }
</style>
