<script lang="ts">
  import { untrack } from "svelte";
  import { act } from "../lib/act";
  import { startTimes } from "../lib/clock";
  import { Drag } from "../lib/drag.svelte";
  import { live } from "../lib/live.svelte";
  import { Moves } from "../lib/moves.svelte";
  import { besides, placeOf, stepOf, type Move, type Step } from "../lib/order";
  import { songEntries } from "../lib/songs";
  import type { Item } from "../lib/types";
  import Confirm from "./Confirm.svelte";
  import type { MenuEntry } from "./Menu.svelte";
  import QueueRow from "./QueueRow.svelte";

  const moves = new Moves();
  const waiting = $derived(moves.over(live.queue ?? []));
  // While a row is dragged the list stays as it was, whatever others do meanwhile.
  let held = $state.raw<Item[] | null>(null);
  const shown = $derived(held ?? waiting);
  // They only change with the state, not with time.
  const starts = $derived(
    live.player ? startTimes(live.player, shown, live.receivedAt, live.receivedAt) : [],
  );

  let list = $state<HTMLElement>();
  let isAsking = $state(false);
  let told = $state(""); // to screen readers

  const drag = new Drag({
    list: () => list,
    ids: () => shown.map((item) => item.id),
    onlift: () => (held = shown),
    ondrop: (from, to) => {
      const seen = shown;
      held = null;
      if (from !== to) move(placeOf(seen, from, to, waiting));
    },
  });
  $effect(() => () => drag.cancel());

  $effect(() => {
    void live.queue;
    untrack(() => moves.arrived());
  });

  function move(move: Move) {
    void moves.make(move, () => act("move", { item_id: move.id, before: move.before }));
    const index = waiting.findIndex((item) => item.id === move.id);
    if (index >= 0) told = `${waiting[index]!.track.title}: ${index + 1}. sırada`;
  }

  function remove(id: string) {
    // Its button goes away. The focus goes on to the song beside it.
    const next = besides(shown, id);
    const row = list?.children[shown.findIndex((item) => item.id === next)];
    row?.querySelector<HTMLElement>("button")?.focus();
    void act("remove", { item_id: id });
  }

  function entriesOf(item: Item): MenuEntry[] {
    const { id } = item;
    // The queue can change while the menu is open, so the place counts when one is chosen.
    const go = (step: Step) => () => {
      const next = stepOf(shown, id, step);
      if (next) move(next);
    };
    return [
      { label: "En üste al", disabled: !stepOf(shown, id, "top"), onselect: go("top") },
      { label: "Yukarı", disabled: !stepOf(shown, id, "up"), onselect: go("up") },
      { label: "Aşağı", disabled: !stepOf(shown, id, "down"), onselect: go("down") },
      ...songEntries(item.track, item),
      { label: "Kaldır", onselect: () => remove(id) },
    ];
  }
</script>

<section aria-label="Kuyruk">
  <header>
    <h2>{shown.length ? `Kuyruk, ${shown.length} şarkı` : "Kuyruk"}</h2>
    <button class="quiet" disabled={shown.length < 2} onclick={() => act("shuffle")}>
      Karıştır
    </button>
    <button class="quiet" disabled={!shown.length} onclick={() => (isAsking = true)}>
      Temizle
    </button>
  </header>

  {#if shown.length}
    <!-- role: without the numbers Safari does not take it for a list. -->
    <!-- svelte-ignore a11y_no_redundant_roles -->
    <ol bind:this={list} class={{ dragging: drag.isActive }} role="list">
      {#each shown as item, index (item.id)}
        <li
          class={{ lifted: index === drag.from }}
          style:transform={drag.transformOf(index)}
          onpointerdown={(event) => drag.press(event, item.id)}
        >
          <QueueRow {item} start={starts[index] ?? null} entries={() => entriesOf(item)} />
        </li>
      {/each}
    </ol>
  {:else if live.queue}
    <p class="mute">Bekleyen şarkı yok. Ekleyince burada sıralanır.</p>
  {/if}
  <p class="unseen" role="status">{told}</p>
</section>

<Confirm
  bind:open={isAsking}
  question="Kuyruk temizlensin mi?"
  details="{shown.length} şarkı kuyruktan çıkar. Çalan şarkı sürer."
  action="Temizle"
  onconfirm={() => act("clear")}
/>

<style>
  section {
    padding: 14px 0 18px;
  }

  header {
    display: flex;
    gap: 14px;
    align-items: center;
    margin-bottom: 4px;
  }

  h2 {
    flex: 1;
  }

  li {
    display: flex;
    gap: var(--gap);
    align-items: center;
    height: var(--row);
    margin-inline: -8px;
    padding-inline: 8px 0;
    border-radius: 10px;
    user-select: none;
    /* Rows that are not on the screen cost nothing, but can still be found and read out. */
    content-visibility: auto;
    contain-intrinsic-height: var(--row);
  }

  .dragging {
    cursor: grabbing;
  }

  .dragging li {
    transition: transform 120ms;
  }

  .dragging .lifted {
    position: relative;
    z-index: 1;
    background: var(--bg);
    content-visibility: visible;
    transition: none;
  }

  @media (max-width: 759px) {
    li {
      gap: 10px;
    }
  }

  @media (prefers-reduced-motion: reduce) {
    .dragging li {
      transition: none;
    }
  }
</style>
