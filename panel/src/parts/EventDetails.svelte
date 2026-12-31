<script lang="ts">
  import { detailsOf } from "../lib/logtext";
  import type { LiveEvent } from "../lib/types";

  /** What is known about an event besides its message. */
  let { event, isOpen = false }: { event: LiveEvent; isOpen?: boolean } = $props();

  const known = $derived(detailsOf(event));
</script>

<!-- The first one only names the kind of event, in the words of the bot's code. -->
{#if known.length > 1}
  <details open={isOpen}>
    <summary class="mute">Ayrıntı</summary>
    <dl>
      {#each known as [name, value], index (index)}
        <dt class="mute">{name}</dt>
        <dd>{value}</dd>
      {/each}
    </dl>
  </details>
{/if}

<style>
  summary {
    display: flex;
    align-items: center;
    width: fit-content;
    min-height: 28px;
    cursor: pointer;
  }

  summary::before {
    content: "+";
    width: 14px;
  }

  [open] summary::before {
    content: "−";
  }

  dl {
    display: grid;
    grid-template-columns: minmax(0, auto) minmax(0, 1fr);
    gap: 2px var(--gap);
    margin: 0 0 6px;
    font-size: var(--small);
  }

  dd {
    margin: 0;
    overflow-wrap: anywhere;
  }

  @media (max-width: 47.4375em), (any-pointer: coarse) {
    summary {
      min-height: var(--touch);
    }
  }
</style>
