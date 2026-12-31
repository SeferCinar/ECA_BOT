<script lang="ts" module>
  const PAUSE = 150; // ms

  let told = 0; // the last one that was shown
</script>

<script lang="ts">
  import { dismiss, toasts } from "../lib/toasts.svelte";
  import Icon from "./Icon.svelte";
  import Text from "./Text.svelte";

  /** In a dialog they are at the top: a sheet has its controls at the bottom. */
  let { atTop = false }: { atTop?: boolean } = $props();

  // A dialog that opens or closes has a new place for them. Screen readers have to know it before
  // something is added, and are not told again what was in the last one.
  let isKnown = $state(false);
  $effect(() => {
    const timer = setTimeout(() => (isKnown = true), PAUSE);
    return () => clearTimeout(timer);
  });
  const shown = $derived(toasts.shown.filter(({ id }) => isKnown || id <= told));
  $effect(() => {
    told = Math.max(told, shown.at(-1)?.id ?? 0);
  });
</script>

<!-- It is always there: screen readers only tell what is added to a place that they know. -->
<div class={["toasts", atTop && "top"]} role="log" aria-label="Bildirimler">
  {#each shown as toast (toast.id)}
    <div class="toast">
      <p><Text text={toast.text} /></p>
      <button class="icon" aria-label="Kapat" title="Kapat" onclick={() => dismiss(toast.id)}>
        <Icon name="close" size={18} />
      </button>
    </div>
  {/each}
</div>

<style>
  .toasts {
    position: fixed;
    right: 0;
    bottom: calc(var(--bar) + 14px + env(safe-area-inset-bottom));
    left: 0;
    z-index: 2;
    display: grid;
    gap: 8px;
    justify-items: center;
    padding: 0 14px;
    pointer-events: none;
  }

  .toast {
    display: flex;
    gap: 6px;
    align-items: center;
    max-width: 560px;
    padding: 4px 6px 4px 18px;
    border-radius: 22px;
    background: var(--ink);
    color: var(--bg);
    pointer-events: auto;
  }

  p {
    padding: 6px 0;
    overflow-wrap: anywhere;
  }

  .toast :focus-visible {
    outline-color: var(--bg);
    outline-offset: -4px;
  }

  @media (max-width: 47.4375em) {
    .toasts {
      bottom: calc(var(--bar) + 66px + env(safe-area-inset-bottom)); /* above the tabs too */
    }
  }

  .toasts.top {
    top: calc(14px + env(safe-area-inset-top));
    bottom: auto;
  }
</style>
