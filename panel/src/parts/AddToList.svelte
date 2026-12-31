<script lang="ts">
  import { addToList } from "../lib/answers";
  import { get } from "../lib/api";
  import { asks, type AskList } from "../lib/asks.svelte";
  import { live } from "../lib/live.svelte";
  import { Question } from "../lib/question.svelte";
  import type { Playlist } from "../lib/types";
  import Failure from "./Failure.svelte";
  import NameForm from "./NameForm.svelte";
  import Waiting from "./Waiting.svelte";

  /** Puts a song into a saved list, or into a new one. For the inside of a dialog. */
  let { ask }: { ask: AskList } = $props();

  const lists = new Question<{ playlists: Playlist[] }>();
  $effect(() => lists.ask("lists", () => get(live.path("/playlists"))));
  // Those of YouTube cannot be changed here.
  const saved = $derived((lists.answer?.playlists ?? []).filter((list) => list.kind === "saved"));
  let isBusy = $state(false);

  async function add(name: string, isNew = false) {
    if (isBusy) return;
    isBusy = true;
    const isDone = await addToList(ask, name, isNew);
    isBusy = false;
    if (!isDone && isNew) lists.again(); // somebody else can have made a list of this name
  }
</script>

<h2>Listeye ekle</h2>
<p class="line mute" dir="auto">{ask.track.title}</p>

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
  oncancel={() => asks.end(ask)}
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

    li button:hover:not(:disabled) .mute {
      color: var(--ink); /* too faint there */
    }
  }
</style>
