<script lang="ts">
  import { nameIn } from "../lib/added";
  import { send } from "../lib/api";
  import { live } from "../lib/live.svelte";
  import { fail, say } from "../lib/toasts.svelte";
  import type { VoiceChannel } from "../lib/types";
  import Text from "./Text.svelte";

  interface Props {
    /** Why the bot could not come by itself, or "". */
    why: string;
    ondone: () => void;
  }

  /** Sends the bot into a voice channel. For the inside of a dialog. */
  let { why, ondone }: Props = $props();

  const channels = $derived(live.voice?.channels ?? []);
  const isThere = $derived(channels.some((channel) => channel.here));
  const waiting = $derived(live.player?.waiting || live.player?.current);
  let joining = $state(""); // the id of the channel

  async function join({ id, name, here }: VoiceChannel) {
    if (joining) return;
    if (here) return ondone();
    joining = id;
    try {
      await send(live.path("/voice/join"), { channel_id: id });
      say(`Bot ${nameIn(name)} kanalında.`);
      ondone();
    } catch (error) {
      fail(error);
    } finally {
      joining = "";
    }
  }
</script>

<h2>Bot hangi kanala gelsin?</h2>
{#if why}<p class="why"><Text text={why} /></p>{/if}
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
      {live.discord === false
        ? "Discord'a şu anda ulaşılamıyor. Bağlanınca kanallar burada görünür."
        : "Sunucuda ses kanalı yok. Discord'da bir tane açınca burada görünür."}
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
  }
</style>
