<script lang="ts">
  import { lengthOf, personOf, timeOf } from "../lib/format";
  import type { Item } from "../lib/types";
  import Cover from "./Cover.svelte";
  import Grip from "./Grip.svelte";
  import Menu, { type MenuEntry } from "./Menu.svelte";

  interface Props {
    item: Item;
    /** Date.now() of when it begins, null if unknown. */
    start: number | null;
    entries: () => MenuEntry[];
  }

  let { item, start, entries }: Props = $props();

  const track = $derived(item.track);
  const person = $derived(personOf(item.requester, item.autoplay));
</script>

<Grip />
<span class="cover"><Cover src={track.thumbnail} lazy /></span>
<span class="song">
  <b class="line" dir="auto" title={track.title}>{track.title}</b>
  <span class="line mute">
    {#if track.artist}<bdi>{track.artist}</bdi>{", "}{/if}
    {#if person === null}autoplay{:else}ekleyen <bdi>{person}</bdi>{/if}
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
</style>
