<script lang="ts">
  import { act } from "../lib/act";
  import { live } from "../lib/live.svelte";

  const chosen = $derived(live.player?.filter ?? null);
  const filters = $derived([
    { name: null, label: "Filtre yok" },
    ...(live.boot?.filters ?? []),
  ]);
  // What was asked for and is not answered yet.
  let sent = $state.raw<{ name: string | null } | null>(null);

  async function choose(event: MouseEvent, name: string | null) {
    if (event.detail > 1) return; // a double click means it once
    if (name === (sent ? sent.name : chosen)) return;
    const own = (sent = { name });
    await act("filter", own);
    if (sent === own) sent = null;
  }
</script>

<div class="filters" role="group" aria-label="Filtre">
  {#each filters as { name, label } (name)}
    <button
      class={["pill", name === chosen && "on"]}
      aria-pressed={name === chosen}
      onclick={(event) => choose(event, name)}>{label}</button
    >
  {/each}
</div>

<style>
  .filters {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }

  /* One line, or the queue below would be out of sight. */
  @media (max-width: 47.4375em) {
    .filters {
      flex-wrap: nowrap;
      margin-inline: calc(-1 * var(--edge));
      padding: 4px var(--edge);
      overflow-x: auto;
      scrollbar-width: none;
    }
  }
</style>
