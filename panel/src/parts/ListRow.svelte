<script lang="ts">
  import { hrefOf } from "../lib/route.svelte";
  import { playList } from "../lib/songs";
  import type { Playlist } from "../lib/types";
  import Icon from "./Icon.svelte";

  /** A list: a click opens it, the button plays it. For the inside of an <li>. */
  let { list }: { list: Playlist } = $props();

  let isBusy = $state(false);

  async function play(event: MouseEvent) {
    if (isBusy || event.detail > 1) return; // a double click means it once
    isBusy = true;
    await playList(list.name);
    isBusy = false;
  }
</script>

<a href={hrefOf("playlist", { name: list.name })} title={list.name}>
  <b class="line" dir="auto">{list.name}</b>
  <span class="mute digits">{list.kind === "linked" ? "bağlı" : `${list.count ?? 0} şarkı`}</span>
</a>
<button
  class="icon"
  aria-label="{list.name}: çal"
  title="Çal"
  disabled={isBusy || list.count === 0}
  onclick={play}
>
  <Icon name="play" />
</button>

<style>
  a {
    display: flex;
    flex: 1;
    gap: var(--gap);
    align-items: center;
    min-width: 0;
    height: 100%;
    padding: 0 8px;
    border-radius: 10px;
    text-decoration: none;
  }

  b {
    flex: 1;
    font-weight: 600;
  }

  .digits {
    flex: none;
  }

  @media (hover: hover) {
    a:hover {
      background: var(--veil);
    }
  }
</style>
