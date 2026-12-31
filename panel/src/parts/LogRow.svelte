<script lang="ts">
  import { clockOf } from "../lib/format";
  import { LEVELS, type Entry, type Level } from "../lib/log";
  import Text from "./Text.svelte";

  interface Props {
    entry: Entry;
    /** A title to show besides, or "". */
    song: string;
    onopen: () => void;
  }

  /** One event of the log. A click shows all that is known about it. */
  let { entry, song, onopen }: Props = $props();
</script>

<button class={["row", entry.level]} aria-haspopup="dialog" onclick={onopen}>
  <time class="digits">{clockOf(entry.ts * 1000)}</time>
  <span class="level">{LEVELS[entry.level as Level]?.name ?? entry.level}</span>
  <span class="words">
    <span class="message"><Text text={entry.message} /></span>
    {#if song}<span class="line mute" dir="auto">{song}</span>{/if}
  </span>
</button>

<style>
  .row {
    display: grid;
    grid-template-columns: 3.875rem 3.25rem minmax(0, 1fr);
    gap: 0 var(--gap);
    align-items: baseline;
    width: calc(100% + 16px);
    min-height: var(--touch);
    margin-inline: -8px;
    padding: 7px 8px;
    border-radius: 10px;
    text-align: start;
  }

  time,
  .level {
    color: var(--mute);
    font-size: var(--small);
  }

  .debug .message {
    color: var(--mute);
  }

  .warning .level {
    color: var(--warn);
    font-weight: 600;
  }

  .error .level,
  .error .message {
    color: var(--bad);
    font-weight: 600;
  }

  .message {
    display: -webkit-box;
    overflow: hidden;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 3;
    line-clamp: 3;
    overflow-wrap: anywhere;
  }

  @media (hover: hover) {
    .row:hover {
      background: var(--veil); /* on --track the small words would be too faint */
    }
  }

  @media (max-width: 47.4375em) {
    .row {
      grid-template-columns: auto minmax(0, 1fr);
    }

    .words {
      grid-column: 1 / -1;
    }
  }
</style>
