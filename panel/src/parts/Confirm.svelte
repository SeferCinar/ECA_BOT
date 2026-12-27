<script lang="ts">
  import Dialog from "./Dialog.svelte";

  interface Props {
    /** Set it to true to ask. */
    open: boolean;
    question: string;
    /** What cannot be undone, or whom it concerns. */
    details?: string;
    /** What the button does, in the same word as the button that asked. */
    action: string;
    onconfirm: () => void;
  }

  let { open = $bindable(), question, details = "", action, onconfirm }: Props = $props();

  function confirm() {
    open = false;
    onconfirm();
  }
</script>

<Dialog bind:open label={question}>
  <h2 class="wrap">{question}</h2>
  {#if details}<p class="mute wrap">{details}</p>{/if}
  <div class="buttons">
    <button class="pill" onclick={() => (open = false)}>Vazgeç</button>
    <button class="pill on" onclick={confirm}>{action}</button>
  </div>
</Dialog>

<style>
  .wrap {
    overflow-wrap: anywhere;
  }

  p {
    margin-top: 6px;
  }

  .buttons {
    display: flex;
    gap: 10px;
    justify-content: flex-end;
    margin-top: 20px;
  }
</style>
