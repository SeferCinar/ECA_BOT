<script lang="ts">
  import { untrack } from "svelte";
  import { Pause } from "../lib/input";

  interface Props {
    label: string;
    /** What is searched for now. */
    value: string;
    /** Gets the text on Enter, or after a pause in typing. */
    onfind: (text: string) => void;
    /** Fewer characters than this count as none. */
    least?: number;
  }

  /** Searches in what the page shows. */
  let { label, value, onfind, least = 1 }: Props = $props();

  let text = $state(untrack(() => value));
  let found = untrack(() => value); // the text that was given last
  const pause = new Pause(find);
  $effect(() => () => pause.stop());

  // It can also come from elsewhere: "back", for example.
  $effect(() => {
    const wanted = value;
    untrack(() => {
      if (wanted === found) return;
      pause.stop();
      text = found = wanted;
    });
  });

  function find(text: string) {
    const wanted = [...text].length < least ? "" : text;
    if (wanted === found) return;
    found = wanted;
    onfind(wanted);
  }

  function submit(event: SubmitEvent) {
    event.preventDefault();
    pause.stop();
    find(text.trim());
  }
</script>

<form role="search" aria-label={label} onsubmit={submit}>
  <input
    class="field"
    type="search"
    bind:value={text}
    aria-label={label}
    placeholder={label}
    autocomplete="off"
    autocapitalize="off"
    spellcheck="false"
    enterkeyhint="search"
    oninput={() => pause.typed(text)}
  />
</form>

<style>
  form {
    max-width: 420px;
    margin: 10px 0;
  }

  .field {
    min-height: 44px;
  }
</style>
