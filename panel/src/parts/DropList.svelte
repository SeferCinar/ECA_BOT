<script lang="ts">
  import { deleteList } from "../lib/answers";
  import { asks, type AskDrop } from "../lib/asks.svelte";

  /** Asks before the open list is deleted. For the inside of a dialog, which stays until it is
   * done: the page behind it is about nothing then. */
  let { ask }: { ask: AskDrop } = $props();

  let isBusy = $state(false);

  async function drop() {
    isBusy = true;
    await deleteList(ask);
    isBusy = false;
  }
</script>

<h2>“<bdi>{ask.name}</bdi>” silinsin mi?</h2>
<p class="mute">{ask.details}</p>
<div>
  <button class="pill" onclick={() => asks.end(ask)}>Vazgeç</button>
  <button class="pill on" disabled={isBusy} onclick={drop}>Sil</button>
</div>

<style>
  h2 {
    overflow-wrap: anywhere;
  }

  p {
    margin-top: 6px;
  }

  div {
    display: flex;
    gap: 10px;
    justify-content: flex-end;
    margin-top: 20px;
  }
</style>
