<script lang="ts">
  import { joinChannel } from "../lib/answers";
  import { asks, type AskVoice } from "../lib/asks.svelte";
  import { live } from "../lib/live.svelte";
  import type { VoiceChannel } from "../lib/types";
  import Text from "./Text.svelte";

  /** Sends the bot into a voice channel. For the inside of a dialog. */
  let { ask }: { ask: AskVoice } = $props();

  const channels = $derived(live.voice?.channels ?? []);
  const isThere = $derived(channels.some((channel) => channel.here));
  const waiting = $derived(live.player?.waiting || live.player?.current);
  let joining = $state(""); // the id of the channel

  async function join(channel: VoiceChannel) {
    if (joining) return;
    if (channel.here) return asks.end(ask);
    joining = channel.id;
    await joinChannel(ask, channel);
    joining = "";
  }
</script>

<h2>Bot hangi kanala gelsin?</h2>
{#if ask.why}<p class="why"><Text text={ask.why} /></p>{/if}
{#if !isThere && waiting}
  <p class="mute">Şarkılar kuyrukta, bot bir ses kanalına gelince çalar.</p>
{/if}

<ul>
  {#each channels as channel (channel.id)}
    <li>
      <button
        aria-current={channel.here ? "true" : undefined}
        disabled={joining !== "" && joining !== channel.id}
        aria-busy={joining === channel.id}
        onclick={() => join(channel)}
      >
        <span class="line" dir="auto">{channel.name}</span>
        <span class="mute digits">
          {#if joining === channel.id}Bağlanıyor{:else}
            {channel.here ? "Bot burada, " : ""}{channel.people ? `${channel.people} kişi` : "boş"}
          {/if}
        </span>
      </button>
    </li>
  {:else}
    <li>
      {#if live.discord === false}
        Discord'a şu anda ulaşılamıyor. Bağlanınca kanallar burada görünür.
      {:else if !live.voice}
        Kanallar yükleniyor.
      {:else}
        Sunucuda ses kanalı yok. Discord'da bir tane açınca burada görünür.
      {/if}
    </li>
  {/each}
</ul>

<style>
  .why {
    margin-top: 6px;
    color: var(--bad);
    overflow-wrap: anywhere;
  }

  .mute {
    margin-top: 4px;
  }

  ul {
    margin: 10px -10px 0;
  }

  button {
    display: flex;
    gap: var(--gap);
    align-items: center;
    justify-content: space-between;
    width: 100%;
    min-height: 44px;
    padding: 0 10px;
    border-radius: 10px;
    text-align: start;
  }

  button .mute {
    flex: none;
    margin: 0;
  }

  button[aria-current] .line {
    font-weight: 700;
  }

  li:not(:has(button)) {
    padding: 0 10px;
  }

  @media (hover: hover) {
    button:hover:not(:disabled) {
      background: var(--track);
    }

    button:hover:not(:disabled) .mute {
      color: var(--ink); /* too faint there */
    }
  }
</style>
