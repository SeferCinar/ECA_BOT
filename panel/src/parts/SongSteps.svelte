<script lang="ts">
  import { asks, type AskSteps } from "../lib/asks.svelte";
  import { copy } from "../lib/copy";
  import { clockOf } from "../lib/format";
  import { live } from "../lib/live.svelte";
  import { daysOf, isSame, LEVELS, merge, type Entry, type Level } from "../lib/log";
  import { askLog } from "../lib/logbook.svelte";
  import { gapsOf, linesOf, songIn } from "../lib/logtext";
  import { now } from "../lib/now.svelte";
  import { Question } from "../lib/question.svelte";
  import { say } from "../lib/toasts.svelte";
  import type { Stored } from "../lib/types";
  import EventDetails from "./EventDetails.svelte";
  import Failure from "./Failure.svelte";
  import Text from "./Text.svelte";

  /** All that happened to one song, or a single event. */
  let { ask }: { ask: AskSteps } = $props();

  const MOST = 200; // the server gives no more at a time

  const { op, event } = $derived(ask);
  const stored = new Question<Stored[]>();
  $effect(() => {
    if (!op) return;
    const query = new URLSearchParams({ op, limit: `${MOST}` });
    stored.ask(op, () => askLog(query), live.changes.events);
  });
  const entries = $derived.by((): Entry[] => {
    if (!op || !stored.answer) return event ? merge([], [event]) : [];
    return merge(
      stored.answer,
      live.events.filter((other) => other.op === op),
    );
  });

  const track = $derived(entries.map(songIn).find((track) => track !== null));
  const link = $derived(/^https?:\/\//.test(track?.link ?? "") ? track?.link : undefined);
  const inOrder = $derived(entries.toReversed());
  const gaps = $derived(new Map(gapsOf(inOrder).map((gap, index) => [inOrder[index]!.key, gap])));

  function show(row: Element) {
    row.scrollIntoView({ block: "nearest" });
  }

  async function copyAll() {
    say((await copy(linesOf(entries))) ? "Adımlar kopyalandı." : "Kopyalanamadı.");
  }
</script>

{#snippet step(entry: Entry, isAsked: boolean)}
  <li class={entry.level} aria-current={isAsked || undefined} {@attach isAsked && show}>
    <span class="when mute digits">
      <time>{clockOf(entry.ts * 1000)}</time>
      <span>{gaps.get(entry.key)}</span>
    </span>
    <div class="what">
      <p>
        {#if entry.level !== "info"}
          <b>{LEVELS[entry.level as Level]?.name ?? entry.level}</b>
        {/if}
        <Text text={entry.message} />
      </p>
      <EventDetails event={entry} isOpen={isAsked} />
    </div>
  </li>
{/snippet}

<h2 dir="auto">{track?.title ?? "Olay"}</h2>
{#if track?.artist}<p class="mute" dir="auto">{track.artist}</p>{/if}
{#if link}<a href={link} target="_blank" rel="noreferrer">Kaynağını aç</a>{/if}

<p class="unseen" role="status">
  {#if op && stored.answer}Adımlar yüklendi{:else if op && stored.isOpen}Yükleniyor{/if}
</p>
{#if op && stored.failure !== null}
  <Failure text={stored.failure} onretry={() => stored.again()} />
{:else if op && !stored.answer}
  <p class="mute" aria-hidden="true">Yükleniyor.</p>
{:else if entries.length >= MOST}
  <p class="mute">Yalnızca son {MOST} adım.</p>
{/if}

<!-- Made anew with the answer, so that the row that was clicked comes into sight. -->
{#key stored.answer !== null}
  {#each daysOf(inOrder, now.today) as { day, entries: ofDay } (day)}
    <h3 class="mute">{day}</h3>
    <ol>
      {#each ofDay as entry (entry.key)}
        {@render step(entry, !!event && isSame(entry, event))}
      {/each}
    </ol>
  {/each}
{/key}

<div class="buttons">
  <button class="pill" disabled={!entries.length} onclick={copyAll}>Kopyala</button>
  <button class="pill on" onclick={() => asks.end(ask)}>Kapat</button>
</div>

<style>
  h2,
  p {
    overflow-wrap: anywhere;
  }

  h3 {
    margin: 14px 0 2px;
    font-weight: 600;
  }

  h3::first-letter {
    text-transform: uppercase;
  }

  a {
    display: inline-flex;
    align-items: center;
    min-height: var(--touch);
    font-size: var(--small);
  }

  li {
    display: grid;
    grid-template-columns: 4.625rem minmax(0, 1fr);
    gap: 0 var(--gap);
    align-items: baseline;
    padding: 6px 0;
    scroll-margin-bottom: 80px; /* the buttons are over the end of the list */
  }

  .when span {
    display: block;
    font-size: var(--tiny);
  }

  .warning b {
    color: var(--warn);
  }

  .error b {
    color: var(--bad);
  }

  .what {
    min-width: 0;
  }

  [aria-current] p {
    font-weight: 600;
  }

  .buttons {
    position: sticky;
    bottom: 0;
    display: flex;
    gap: 10px;
    justify-content: flex-end;
    margin-bottom: -22px; /* into the padding of the dialog */
    padding: 12px 0 calc(16px + env(safe-area-inset-bottom));
    background: var(--bg);
  }
</style>
