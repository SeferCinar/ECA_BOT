<script lang="ts">
  import { send } from "../lib/api";
  import { asks } from "../lib/asks.svelte";
  import { live } from "../lib/live.svelte";
  import { fail } from "../lib/toasts.svelte";

  const channel = $derived(live.voice?.channel ?? null);
  let isLeaving = $state(false);

  async function leave() {
    isLeaving = true;
    try {
      await send(live.path("/voice/leave"));
    } catch (error) {
      fail(error);
    } finally {
      isLeaving = false;
    }
  }
</script>

{#if live.voice}
  <div class="voice">
    <span class="where">
      <span class="line mute">{channel ? "Ses kanalı" : "Bot ses kanalında değil"}</span>
      {#if channel}<b class="line" dir="auto" title={channel.name}>{channel.name}</b>{/if}
    </span>
    <button class="pill" onclick={() => (asks.voice = { why: "" })}>
      {channel ? "Kanal değiştir" : "Kanal seç"}
    </button>
    {#if channel}
      <button class="pill" disabled={isLeaving} onclick={leave}>Kanaldan ayrıl</button>
    {/if}
  </div>
{/if}

<style>
  .voice {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
    min-width: 0;
  }

  .where {
    min-width: 0;
    max-width: 200px;
    margin-inline-end: 6px;
  }

  b {
    font-weight: 600;
  }
</style>
