<script lang="ts" module>
  // The dialogs that are open, the topmost last. All else on the page is dead meanwhile.
  let stack = $state.raw<symbol[]>([]);

  export const dialogs = {
    get areOpen() {
      return stack.length > 0;
    },
  };
</script>

<script lang="ts">
  import { untrack, type Snippet } from "svelte";
  import Toasts from "./Toasts.svelte";

  interface Props {
    /** Set it to true to open the dialog. Closing sets it back. */
    open: boolean;
    label: string;
    /** From the lower edge of the screen, for phones. */
    isSheet?: boolean;
    /** For text to read rather than a question. */
    isWide?: boolean;
    children: Snippet;
  }

  let { open = $bindable(), label, isSheet = false, isWide = false, children }: Props = $props();
  let dialog = $state<HTMLDialogElement>();
  let content = $state<HTMLElement>();

  const self = Symbol();
  $effect(() => {
    if (!open) return;
    stack = [...untrack(() => stack), self];
    return () => (stack = stack.filter((other) => other !== self));
  });

  // Escape closes it, and the focus goes back to where it was: the browser does both, but the
  // latter only if the dialog is closed before it is taken away.
  $effect(() => {
    if (!open) {
      dialog?.close();
      return;
    }
    dialog?.showModal(); // the first button has the focus now, which suits a question
    if (isSheet) content?.focus();
  });

  /** What had the focus before can be gone, for example with its row. */
  function closed() {
    open = false;
    const active = document.activeElement;
    if (active !== document.body && !dialog?.contains(active)) return;
    const around = [...document.querySelectorAll<HTMLElement>("dialog[open] > .content")].at(-1);
    (around ?? document.querySelector("main"))?.focus({ preventScroll: true });
  }
</script>

<!-- A click on the dialog itself is one beside its content. For the keyboard there is Escape. -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog
  bind:this={dialog}
  class={{ sheet: isSheet, wide: isWide }}
  aria-label={label}
  onclose={closed}
  onclick={(event) => event.target === dialog && (open = false)}
>
  {#if open}
    <div bind:this={content} class="content" tabindex="-1">{@render children()}</div>
    {#if stack.at(-1) === self}<Toasts atTop />{/if}
  {/if}
</dialog>

<style>
  dialog {
    width: min(420px, calc(100vw - 28px));
    max-height: calc(100dvh - 28px);
    padding: 0;
    overflow: auto;
    overscroll-behavior: contain;
    border: 0;
    border-radius: 16px;
    background: var(--bg);
    color: var(--ink);
  }

  .wide {
    width: min(680px, calc(100vw - 28px));
  }

  dialog::backdrop {
    background: var(--veil);
  }

  .content {
    padding: 22px;
    outline: none;
  }

  .sheet {
    width: 100%;
    max-width: none;
    margin-bottom: 0;
    border-radius: 16px 16px 0 0;
  }

  .sheet .content {
    padding-bottom: calc(22px + env(safe-area-inset-bottom));
  }
</style>
