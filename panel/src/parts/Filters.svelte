<script lang="ts">
  import { act } from "../lib/act";
  import { live } from "../lib/live.svelte";

  const chosen = $derived(live.player?.filter ?? null);
  const filters = $derived([
    { name: null, label: "Filtre yok" },
    ...(live.boot?.filters ?? []),
  ]);
</script>

<div class="filters" role="group" aria-label="Filtre">
  {#each filters as { name, label } (name)}
    <button
      class={["pill", name === chosen && "on"]}
      aria-pressed={name === chosen}
      onclick={() => name === chosen || act("filter", { name })}>{label}</button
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
  @media (max-width: 759px) {
    .filters {
      flex-wrap: nowrap;
      margin-inline: calc(-1 * var(--edge));
      padding: 4px var(--edge);
      overflow-x: auto;
      scrollbar-width: none;
    }
  }
</style>
