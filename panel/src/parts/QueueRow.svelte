<script lang="ts">
  import { lengthOf, timeOf } from "../lib/format";
  import type { Item } from "../lib/types";
  import Cover from "./Cover.svelte";
  import Icon from "./Icon.svelte";
  import Menu, { type MenuEntry } from "./Menu.svelte";

  interface Props {
    item: Item;
    /** Date.now() of when it begins, null if unknown. */
    start: number | null;
    entries: () => MenuEntry[];
  }

  let { item, start, entries }: Props = $props();

  const track = $derived(item.track);
  const from = $derived(item.autoplay ? "autoplay" : `ekleyen ${item.requester}`);
</script>

<span class="grip" data-grip aria-hidden="true"><Icon name="grip" /></span>
<span class="cover"><Cover src={track.thumbnail} lazy /></span>
<span class="song">
  <b class="line" dir="auto" title={track.title}>{track.title}</b>
  <span class="line mute">
    {#if track.artist}<bdi>{track.artist}</bdi>{", "}{/if}<bdi>{from}</bdi>
  </span>
</span>
<span class="when digits">
  {#if start !== null}<span title="Başlayacağı saat">{timeOf(start)}</span>{/if}
  {#if track.duration !== null}
    <span class="length" title="Süresi">{lengthOf(track.duration)}</span>
  {/if}
</span>
<Menu label={track.title} {entries} />

<style>
  .cover {
    flex: none;
    width: 40px;
  }

  .song {
    flex: 1;
    min-width: 0;
  }

  b {
    font-weight: 600;
  }

  .when {
    display: grid;
    flex: none;
    justify-items: end;
    font-size: var(--small);
    line-height: 1.35;
  }

  .length {
    color: var(--mute);
    font-size: var(--tiny);
  }

  /* A mouse takes the row anywhere, a finger needs a place that does not scroll. */
  .grip {
    display: none;
    flex: none;
    place-items: center;
    width: 32px;
    height: var(--touch);
    margin-inline: -8px -4px;
    color: var(--mute);
    touch-action: none;
  }

  @media (any-pointer: coarse) {
    .grip {
      display: grid;
    }
  }
</style>
