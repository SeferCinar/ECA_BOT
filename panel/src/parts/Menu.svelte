<script lang="ts" module>
  export interface MenuEntry {
    label: string;
    disabled?: boolean;
    onselect: () => void;
  }
</script>

<script lang="ts">
  import { tick } from "svelte";
  import { swallowClick } from "../lib/press";
  import Icon from "./Icon.svelte";

  /** The button "⋮" and its menu. `entries` is only asked for when the menu opens. */
  let { label, entries }: { label: string; entries: () => MenuEntry[] } = $props();

  const GAP = 6; // px to the button and to the edges of the window

  let button: HTMLButtonElement;
  let menu = $state<HTMLElement>();
  let shown = $state.raw<MenuEntry[] | null>(null);

  async function open() {
    shown = entries();
    await tick();
    if (!menu) return;
    menu.showPopover(); // above everything, whatever cuts off the row around it
    const place = button.getBoundingClientRect();
    const below = place.bottom + GAP;
    const fits = below + menu.offsetHeight + GAP <= innerHeight;
    menu.style.top = `${Math.max(GAP, fits ? below : place.top - GAP - menu.offsetHeight)}px`;
    menu.style.left = `${Math.max(GAP, place.right - menu.offsetWidth)}px`;
    items()[0]?.focus({ preventScroll: true });
  }

  /** Close it when something else is done. Only an open menu listens: a list can have hundreds. */
  function watch(menu: HTMLElement) {
    const listening = new AbortController();
    const options = { signal: listening.signal, capture: true };
    const leave = () => close(false);
    const press = ({ target }: Event) => {
      if (menu.contains(target as Node) || button.contains(target as Node)) return;
      leave();
      swallowClick(); // it was for closing the menu, not for the song under the pointer
    };
    window.addEventListener("pointerdown", press, options);
    window.addEventListener("scroll", leave, options);
    window.addEventListener("resize", leave, options);
    return () => listening.abort();
  }

  function close(isBack = true) {
    if (!shown) return;
    shown = null;
    if (isBack) button.focus();
  }

  async function select(entry: MenuEntry) {
    close();
    entry.onselect();
    await tick();
    // A row that moved within its list loses the focus.
    if (button?.isConnected && document.activeElement === document.body) button.focus();
  }

  const items = () => [
    ...(menu?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? []),
  ];

  function onkeydown(event: KeyboardEvent) {
    const all = items();
    const index = all.findIndex((item) => item === document.activeElement);
    const next = {
      ArrowDown: (index + 1) % all.length,
      ArrowUp: (index - 1 + all.length) % all.length,
      Home: 0,
      End: all.length - 1,
    }[event.key];
    if (next !== undefined) {
      event.preventDefault();
      all[next]?.focus();
    } else if (event.key === "Escape" || event.key === "Tab") {
      event.preventDefault(); // Escape would also close a dialog around it
      event.stopPropagation();
      close();
    }
  }
</script>

<button
  bind:this={button}
  class="icon"
  aria-label="{label}: seçenekler"
  title="Seçenekler"
  aria-haspopup="menu"
  aria-expanded={shown !== null}
  onclick={() => (shown ? close() : open())}
>
  <Icon name="more" />
</button>

{#if shown}
  <div
    bind:this={menu}
    {@attach watch}
    class="menu"
    role="menu"
    aria-label={label}
    tabindex="-1"
    popover="manual"
    {onkeydown}
  >
    {#each shown as entry (entry.label)}
      <button role="menuitem" tabindex="-1" disabled={entry.disabled} onclick={() => select(entry)}>
        {entry.label}
      </button>
    {/each}
  </div>
{/if}

<style>
  .menu {
    position: fixed;
    inset: auto;
    min-width: 150px;
    max-width: calc(100vw - 12px);
    margin: 0;
    padding: 6px;
    border: 1px solid var(--track);
    border-radius: 14px;
    background: var(--bg);
    color: var(--ink);
  }

  .menu button {
    display: block;
    width: 100%;
    min-height: var(--touch);
    padding: 0 12px;
    border-radius: 10px;
    text-align: start;
  }

  .menu button:focus-visible,
  .menu button:hover:not(:disabled) {
    outline: none;
    background: var(--track);
  }
</style>
