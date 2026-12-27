<script lang="ts">
  import { asEntry, moveSong, removeSong } from "../lib/lists.svelte";
  import { songEntries } from "../lib/songs";
  import { Sorting } from "../lib/sorting.svelte";
  import type { Track } from "../lib/types";
  import Grip from "./Grip.svelte";
  import type { MenuEntry } from "./Menu.svelte";
  import SortableList from "./SortableList.svelte";
  import TrackRow from "./TrackRow.svelte";

  /** The songs of a saved list, which can be sorted and taken out. */
  let { list, songs }: { list: string; songs: Track[] } = $props();

  const entries = $derived(songs.map(asEntry));
  const sorting = new Sorting<ReturnType<typeof asEntry>>({
    list: () => entries,
    titleOf: ({ track }) => track.title,
    send: (move) => moveSong(list, move),
  });

  function remove(track: Track) {
    sorting.leave(track.key);
    void removeSong(list, track);
  }

  function menuOf(track: Track): MenuEntry[] {
    return [
      ...songEntries(track),
      ...sorting.steps(track.key),
      { label: "Listeden çıkar", onselect: () => remove(track) },
    ];
  }
</script>

<SortableList {sorting}>
  {#snippet row({ track })}
    <Grip isAlways />
    <TrackRow {track} entries={() => menuOf(track)} />
  {/snippet}
  {#snippet empty()}
    <p class="mute">Bu liste boş. Yukarıya bir şarkı adı ya da link yaz.</p>
  {/snippet}
</SortableList>
