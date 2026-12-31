<script lang="ts">
  import { alertsOf } from "../lib/alerts";
  import { whenOf } from "../lib/format";
  import { live } from "../lib/live.svelte";
  import { now } from "../lib/now.svelte";
  import { go } from "../lib/route.svelte";
  import { screen } from "../lib/screen.svelte";
  import Text from "./Text.svelte";

  const alerts = $derived(alertsOf(live));
  // The strip stays short: the most important one, on a phone without its details.
  let isOpen = $state(false);
  const others = $derived(alerts.length - 1);
  const isShort = $derived(screen.isPhone && !isOpen);
  const hasMore = $derived(others > 0 || (screen.isPhone && !!alerts[0]?.details));
  $effect(() => {
    if (!alerts.length) isOpen = false; // the next problem is another one
  });

  /** A link to the address that is open does nothing by itself, but its place can be far away. */
  function follow(event: MouseEvent & { currentTarget: HTMLAnchorElement }) {
    const { hash } = event.currentTarget;
    if (location.hash !== hash || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    go(hash, true);
  }
</script>

<div class="alerts" role="status" aria-atomic="false">
  {#each isOpen ? alerts : alerts.slice(0, 1) as alert, index (alert.id)}
    <div class="alert">
      <p>
        <b>{alert.title}</b>
        {alert.text}
        {#if alert.since}<span class="digits">Başlangıcı: {whenOf(alert.since, now.today)}.</span>{/if}
        {#if alert.details && !isShort}<Text text={alert.details} />{/if}
      </p>
      <div class="buttons">
        {#if index === 0 && hasMore}
          <button class="more" aria-expanded={isOpen} onclick={() => (isOpen = !isOpen)}>
            {#if isOpen}Daralt{:else if others > 0}{others} uyarı daha{:else}Ayrıntı{/if}
          </button>
        {/if}
        {#if alert.reload}
          <button class="full" onclick={() => location.reload()}>{alert.reload}</button>
        {/if}
        {#if alert.link}
          <a class="full" href={alert.link.href} onclick={follow}>{alert.link.label}</a>
        {/if}
      </div>
    </div>
  {/each}
</div>

<style>
  .alerts {
    display: grid;
    gap: 8px;
  }

  .alert {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 12px;
    align-items: center;
    justify-content: flex-end;
    min-height: 46px;
    padding: 7px 7px 7px 18px;
    border-radius: 23px;
    background: var(--strip);
    color: var(--strip-ink);
  }

  .alert:first-child {
    margin-top: var(--gap);
  }

  p {
    flex: 1 1 240px;
    overflow-wrap: anywhere;
  }

  b {
    margin-inline-end: 2px;
  }

  .buttons {
    display: flex;
    flex: none;
    gap: 6px;
  }

  button,
  a {
    display: flex;
    align-items: center;
    min-height: max(32px, var(--touch));
    padding: 0 14px;
    border-radius: 22px;
    font-weight: 600;
    text-decoration: none;
  }

  .more {
    padding-inline: 8px;
    text-decoration: underline;
  }

  .full {
    background: var(--strip-ink);
    color: var(--strip);
  }

  @media (hover: hover) {
    button:hover,
    a:hover {
      opacity: 0.86;
    }
  }

  .alert :focus-visible {
    outline-color: var(--strip-ink);
  }
</style>
