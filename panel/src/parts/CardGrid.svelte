<script lang="ts">
  import { hrefOf } from "../lib/route.svelte";
  import type { Card } from "../lib/types";
  import Cover from "./Cover.svelte";

  interface Props {
    /** Albums and playlists. Each leads to its songs. */
    cards: Card[];
    /** One of several groups on a page: on a phone to be pushed sideways. */
    isShelf?: boolean;
  }

  let { cards, isShelf = false }: Props = $props();
</script>

<!-- The same card can come twice, so its ref is no key for the list. -->
<ul class={{ shelf: isShelf }}>
  {#each cards as card, index (index)}
    <li>
      <a href={hrefOf("collection", { ref: card.ref })} title={card.title}>
        <Cover src={card.thumbnail} lazy />
        <b dir="auto">{card.title}</b>
        {#if card.subtitle}<span class="line mute" dir="auto">{card.subtitle}</span>{/if}
      </a>
    </li>
  {/each}
</ul>

<style>
  ul {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(136px, 1fr));
    gap: 20px 16px;
    padding-top: 6px;
  }

  li {
    min-width: 0;
  }

  a {
    display: block;
    border-radius: var(--corner);
    text-decoration: none;
  }

  b {
    display: -webkit-box;
    margin-top: 8px;
    overflow: hidden;
    overflow-wrap: anywhere;
    font-weight: 600;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    line-clamp: 2;
  }

  @media (hover: hover) {
    a:hover b {
      text-decoration: underline;
    }
  }

  @media (max-width: 47.4375em) {
    .shelf {
      grid-template-columns: none;
      grid-auto-columns: 136px;
      grid-auto-flow: column;
      gap: 12px;
      margin-inline: calc(-1 * var(--edge));
      padding: 6px var(--edge) 4px; /* room for the mark of the focus */
      overflow-x: auto;
      scrollbar-width: none;
    }
  }
</style>
