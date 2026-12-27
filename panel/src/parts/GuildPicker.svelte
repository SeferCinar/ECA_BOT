<script lang="ts">
  import { live } from "../lib/live.svelte";

  const guilds = $derived(live.boot?.guilds ?? []);
</script>

{#if guilds.length > 1}
  <select
    class="pill"
    aria-label="Sunucu"
    title="Sunucu"
    value={live.guild}
    onchange={(event) => live.choose(event.currentTarget.value)}
  >
    {#each guilds as guild (guild.id)}
      <option value={guild.id}>{guild.name}</option>
    {/each}
  </select>
{/if}

<style>
  select {
    max-width: min(100%, 260px);
    border: 0;
    text-overflow: ellipsis;
    cursor: pointer;
  }

  /* The list that opens is drawn by the system. */
  option {
    background: var(--bg);
    color: var(--ink);
  }
</style>
