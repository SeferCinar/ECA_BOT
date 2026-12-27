<script lang="ts">
  import { addText } from "../lib/lists.svelte";

  /** Puts a song at the end of a saved list, by its name or its link. */
  let { list }: { list: string } = $props();

  let text = $state("");
  let isBusy = $state(false);

  async function submit(event: SubmitEvent) {
    event.preventDefault();
    const wanted = text.trim();
    if (isBusy || !wanted) return;
    isBusy = true;
    const isDone = await addText(list, wanted);
    isBusy = false;
    if (isDone && text.trim() === wanted) text = ""; // somebody can have typed on
  }
</script>

<form onsubmit={submit}>
  <input
    class="field"
    bind:value={text}
    aria-label="Bu listeye eklenecek şarkının adı ya da linki"
    placeholder="Listeye eklenecek şarkı ya da link"
    autocomplete="off"
    autocapitalize="off"
    spellcheck="false"
    enterkeyhint="done"
  />
  <button class="pill" disabled={isBusy || !text.trim()}>Ekle</button>
</form>

<style>
  form {
    display: flex;
    gap: 8px;
    align-items: center;
    max-width: 520px;
    margin-bottom: 10px;
  }

  .field {
    min-height: 44px;
    text-overflow: ellipsis;
  }

  .pill {
    min-height: 44px;
  }
</style>
