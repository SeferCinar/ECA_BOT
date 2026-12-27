<script lang="ts">
  import { untrack } from "svelte";

  interface Props {
    label: string;
    /** What stands there at first. */
    proposal?: string;
    /** What the button does. */
    action: string;
    /** The dialog around it is there for the name: typing can begin at once. */
    isFirst?: boolean;
    /** Gets the name. Until it is done the button cannot be pressed again. */
    onname: (name: string) => Promise<unknown>;
    oncancel: () => void;
  }

  let { label, proposal = "", action, isFirst = false, onname, oncancel }: Props = $props();

  let name = $state(untrack(() => proposal));
  let isBusy = $state(false);

  async function submit(event: SubmitEvent) {
    event.preventDefault();
    if (isBusy || !name.trim()) return;
    isBusy = true;
    await onname(name.trim());
    isBusy = false;
  }
</script>

<form onsubmit={submit}>
  <label>
    <span class="mute">{label}</span>
    <!-- svelte-ignore a11y_autofocus -->
    <input
      class="field"
      bind:value={name}
      autofocus={isFirst}
      autocomplete="off"
      enterkeyhint="done"
      onfocus={(event) => event.currentTarget.select()}
    />
  </label>
  <div class="buttons">
    <button class="pill" type="button" onclick={oncancel}>Vazgeç</button>
    <button class="pill on" disabled={isBusy || !name.trim()}>{action}</button>
  </div>
</form>

<style>
  form {
    display: grid;
    gap: 14px;
    margin-top: 14px;
  }

  label {
    display: grid;
    gap: 6px;
  }

  .field {
    min-height: 44px;
    background: var(--track);
  }

  .buttons {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    justify-content: flex-end;
  }
</style>
