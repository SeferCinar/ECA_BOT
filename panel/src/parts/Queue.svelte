<script lang="ts">
  import { act } from "../lib/act";
  import { startTimes } from "../lib/clock";
  import { live } from "../lib/live.svelte";
  import { songEntries } from "../lib/songs";
  import { Sorting } from "../lib/sorting.svelte";
  import type { Item } from "../lib/types";
  import Confirm from "./Confirm.svelte";
  import type { MenuEntry } from "./Menu.svelte";
  import QueueRow from "./QueueRow.svelte";
  import SortableList from "./SortableList.svelte";

  const sorting = new Sorting<Item>({
    list: () => live.queue ?? [],
    titleOf: (item) => item.track.title,
    send: ({ id, before }) => act("move", { item_id: id, before }),
  });
  const shown = $derived(sorting.shown);
  // They only change with the state, not with time.
  const starts = $derived(
    live.player ? startTimes(live.player, shown, live.receivedAt, live.receivedAt) : [],
  );

  let isAsking = $state(false);

  function remove(id: string) {
    sorting.leave(id);
    void act("remove", { item_id: id });
  }

  function entriesOf(item: Item): MenuEntry[] {
    return [
      ...sorting.steps(item.id),
      ...songEntries(item.track, item),
      { label: "Kaldır", onselect: () => remove(item.id) },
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

  <SortableList {sorting}>
    {#snippet row(item, index)}
      <QueueRow {item} start={starts[index] ?? null} entries={() => entriesOf(item)} />
    {/snippet}
    {#snippet empty()}
      {#if live.queue}
        <p class="mute">Bekleyen şarkı yok. Ekleyince burada sıralanır.</p>
      {/if}
    {/snippet}
  </SortableList>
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
</style>
