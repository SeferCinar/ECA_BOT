<script lang="ts">
  import { nameIn } from "../lib/added";
  import { get, send } from "../lib/api";
  import { live } from "../lib/live.svelte";
  import { Question } from "../lib/question.svelte";
  import { fail, say } from "../lib/toasts.svelte";
  import type { Playlist, Track } from "../lib/types";
  import Failure from "./Failure.svelte";
  import NameForm from "./NameForm.svelte";
  import Waiting from "./Waiting.svelte";

  /** Puts a song into a saved list, or into a new one. For the inside of a dialog, which
   * `ondone` closes. */
  let { track, ondone }: { track: Track; ondone: () => void } = $props();

  const lists = new Question<{ playlists: Playlist[] }>();
  $effect(() => lists.ask("lists", () => get(live.path("/playlists"))));
  // Those of YouTube cannot be changed here.
  const saved = $derived((lists.answer?.playlists ?? []).filter((list) => list.kind === "saved"));
  let isBusy = $state(false);

  async function add(name: string, isNew = false) {
    if (isBusy) return;
    isBusy = true;
    try {
      if (isNew) await send(live.path("/playlists/create"), { name });
      const body = { name, key: track.key };
      const done = await send<{ name: string; title: string }>(live.path("/playlists/add"), body);
      say(`${nameIn(done.title)}, ${nameIn(done.name)} listesine eklendi.`);
      ondone();
    } catch (error) {
      fail(error);
      if (isNew) lists.again(); // it can be there now, although the song is not in it
    } finally {
      isBusy = false;
    }
  }
</script>

<h2>Listeye ekle</h2>
<p class="line mute" dir="auto">{track.title}</p>

{#if lists.failure !== null}
  <Failure text={lists.failure} onretry={() => lists.again()} />
{:else if lists.isOpen}
  <Waiting of="songs" count={3} />
{:else if saved.length}
  <ul>
    {#each saved as { name, count } (name)}
      <li>
        <button disabled={isBusy} onclick={() => add(name)}>
          <span class="line" dir="auto">{name}</span>
          <span class="mute digits">{count ?? 0} şarkı</span>
        </button>
      </li>
    {/each}
  </ul>
{:else}
  <p class="none">Kayıtlı liste yok. Bir ad yaz, şarkı yeni listeye eklensin.</p>
{/if}
<NameForm
  label="Yeni liste"
  action="Oluştur ve ekle"
  onname={(name) => add(name, true)}
  oncancel={ondone}
/>

<style>
  ul {
    max-height: 40dvh;
    margin: 10px -10px 0;
    overflow-y: auto;
  }

  li button {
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

  li button:focus-visible {
    outline-offset: -2px;
  }

  .digits {
    flex: none;
  }

  .none {
    margin-top: var(--gap);
  }

  @media (hover: hover) {
    li button:hover:not(:disabled) {
      background: var(--track);
    }
  }
</style>
