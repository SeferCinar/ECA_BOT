<script lang="ts">
  import { untrack } from "svelte";
  import { kindIn } from "../lib/explore";
  import { focusPage } from "../lib/focus";
  import { kindOf, listIn, Typing } from "../lib/input";
  import { live } from "../lib/live.svelte";
  import { go, hrefOf, route } from "../lib/route.svelte";
  import { screen } from "../lib/screen.svelte";
  import { addLink } from "../lib/songs";
  import { dialogs } from "./Dialog.svelte";
  import Icon from "./Icon.svelte";

  const ACTIONS = { "song-link": "Ekle", "list-link": "Listeyi aç" };

  let input: HTMLInputElement;
  let text = $state("");
  let isAdding = $state(false);
  let isDraft = false; // the search that is open came by itself, and somebody still types
  let shown = ""; // the search that the box has shown last

  const kind = $derived(kindOf(text));
  /** What the open page has searched for. */
  const searched = $derived(route.page === "explore" ? (route.query.get("q") ?? "") : "");
  const typing = new Typing((text) => search(text, true));

  // The address leads: "back" also brings the text of the search back.
  $effect(() => {
    void route.entry;
    const wanted = searched;
    untrack(() => {
      typing.stop();
      if (wanted === shown) return;
      isDraft = false;
      text = shown = wanted;
    });
  });
  $effect(() => () => typing.stop());

  // Without a song there is one thing to do. Whoever is busy elsewhere is left alone.
  const needsSong = $derived(
    route.page === "play" && live.player?.current === null && !live.player.waiting,
  );
  $effect(() => {
    if (!needsSong || untrack(() => screen.isPhone || dialogs.areOpen)) return;
    if (!matchMedia("(pointer: fine)").matches) return; // it would open the keyboard on the screen
    const { activeElement } = document;
    if (activeElement?.matches("body, main, nav *")) input.focus();
  });

  /** All searches of one go of typing are one step in the history. */
  function search(q: string, isTyping: boolean) {
    const instead = isDraft;
    isDraft = isTyping;
    if (q === searched) return;
    shown = q; // the box has it already, perhaps with a space that the next word needs
    const kind = searched ? kindIn(route.query) : "songs";
    go(hrefOf("explore", kind === "songs" ? { q } : { q, kind }), instead);
  }

  /** Somebody turned to something else, or a dialog opened: a search that comes now would take the
   * page away from under it. The text stays for Enter. */
  function leave() {
    typing.stop();
    isDraft = false;
  }

  async function submit(event: SubmitEvent) {
    event.preventDefault();
    typing.stop();
    const wanted = text.trim();
    if (!wanted) {
      input.focus();
    } else if (kind === "text") {
      search(wanted, false);
      if (screen.isPhone) focusPage(); // the keyboard covers what was found
    } else if (kind === "list-link") {
      text = "";
      input.blur(); // to the list
      go(hrefOf("collection", { ref: listIn(wanted) ?? "" }));
    } else if (!isAdding) {
      isAdding = true;
      const isDone = await addLink(wanted);
      isAdding = false;
      if (isDone && text.trim() === wanted) text = "";
    }
  }
</script>

<form role="search" onsubmit={submit}>
  <input
    bind:this={input}
    bind:value={text}
    class="field"
    type="search"
    aria-label="Şarkı adı, link ya da liste linki"
    placeholder="Şarkı adı, link ya da liste linki"
    autocomplete="off"
    autocapitalize="off"
    spellcheck="false"
    enterkeyhint={kind === "text" ? "search" : "go"}
    oninput={() => typing.typed(text)}
    onblur={leave}
  />
  {#if kind === "text"}
    <button class="icon" aria-label="Ara" title="Ara"><Icon name="search" /></button>
  {:else}
    <button class="pill on" disabled={isAdding}>{ACTIONS[kind]}</button>
  {/if}
</form>

<style>
  form {
    display: flex;
    flex: 1 1 220px;
    gap: 6px;
    align-items: center;
    min-width: 0;
    height: 46px;
    padding-right: 5px;
    border-radius: 23px;
    background: var(--veil);
  }

  .field {
    flex: 1;
    height: 100%;
    background: none;
    text-overflow: ellipsis;
  }

  form:has(.field:focus-visible) {
    outline: 2px solid var(--ink);
    outline-offset: 2px;
  }

  .field:focus-visible {
    outline: none;
  }
</style>
