<script lang="ts" module>
  import { askLog } from "../lib/logbook.svelte";
  import { Question } from "../lib/question.svelte";
  import type { Stored } from "../lib/types";

  // They outlive the page: opening it again asks nothing.
  const ofSong = new Question<Stored[]>();
  const lastEnd = new Question<Stored[]>();
</script>

<script lang="ts">
  import { asks } from "../lib/asks.svelte";
  import { clockOf, dayOf } from "../lib/format";
  import { elapsedOf } from "../lib/jobs";
  import { live } from "../lib/live.svelte";
  import { merge } from "../lib/log";
  import { songIn } from "../lib/logtext";
  import { escaped } from "../lib/markup";
  import { now } from "../lib/now.svelte";
  import { doingNow, failureIn, stepsOf } from "../lib/steps";
  import type { LiveEvent } from "../lib/types";
  import Text from "./Text.svelte";

  /** What happened to the current song so far. If nothing plays because the last one failed: to
   * that one, and why it could not be played. `isShort`: only what is not as it should be. */
  let { isShort = false }: { isShort?: boolean } = $props();

  const player = $derived(live.player);
  const current = $derived(player?.current ?? null);
  const isIdle = $derived(player?.state === "idle" && !current);

  // The song that failed last. That can have been before the panel was opened, or without a
  // connection.
  const isEnd = ({ kind }: LiveEvent) => kind === "play_ended";
  const heardEnd = $derived(live.events.findLast(isEnd) ?? null);
  $effect(() => {
    if (!isIdle) return;
    const query = new URLSearchParams({ kind: "play_ended", limit: "1" });
    lastEnd.ask(live.guild, () => askLog(query), live.changes.events);
  });
  const failed = $derived(failureIn(player, heardEnd, lastEnd.answer?.[0] ?? null));
  const day = $derived(failed && dayOf(failed.ts * 1000, now.today));

  const op = $derived(current?.id ?? failed?.op ?? null);
  $effect(() => {
    if (!op) return;
    const query = new URLSearchParams({ op, limit: "200" });
    ofSong.ask(`${live.guild} ${op}`, () => askLog(query), live.changes.events);
  });
  // The answer can still be that of the song before.
  const events = $derived(
    merge(
      ofSong.answer ?? [],
      live.events.filter((event) => event.op === op),
    ).filter((event) => event.op === op),
  );

  const asked = $derived.by(() => {
    const isAutoplay = current ? current.autoplay : failed?.data.autoplay === true;
    if (isAutoplay) return "Autoplay seçti";
    const who = current?.requester ?? failed?.data.requester_name;
    return typeof who === "string" && who ? `${escaped(who)} istedi` : "İstendi";
  });
  const steps = $derived(stepsOf(events, asked, failed !== null));
  const waiting = $derived(player?.state === "preparing" ? doingNow(events) : null);
  const shown = $derived.by(() => {
    if (!isShort) return steps;
    const last = waiting ? undefined : steps.at(-1);
    return last?.isBad ? [last] : [];
  });
</script>

{#if op && (shown.length || waiting)}
  <section aria-label="Şarkının adımları">
    {#if failed}
      <h2>
        Çalınamayan son şarkı{day === "bugün" ? "" : `, ${day}`}:
        <bdi>{songIn(failed)?.title}</bdi>
      </h2>
    {:else if !isShort}
      <h2>Bu şarkının adımları</h2>
    {/if}
    <ol>
      {#each shown as step (step.key)}
        <li class={{ bad: step.isBad }}>
          <time class="digits">{clockOf(step.ts * 1000)}</time>
          <span><Text text={step.text} /></span>
        </li>
      {/each}
      {#if waiting}
        <li>
          <time class="digits">
            {waiting.since === null ? "" : elapsedOf(0, waiting.since * 1000, now.ofBot)}
          </time>
          <span>{waiting.text}</span>
        </li>
      {/if}
    </ol>
    {#if !isShort || failed}
      <button class="quiet" onclick={() => (asks.steps = { op })}>Ayrıntılı göster</button>
    {/if}
  </section>
{/if}

<style>
  section {
    margin-top: 20px;
  }

  h2 {
    margin-bottom: 4px;
    overflow-wrap: anywhere;
  }

  li {
    display: grid;
    grid-template-columns: 4.75rem minmax(0, 1fr);
    gap: 10px;
    padding: 3px 0;
    color: var(--mute);
    overflow-wrap: anywhere;
  }

  /* How it is now, at a glance. */
  li:last-child {
    color: var(--ink);
    font-weight: 600;
  }

  .bad span {
    color: var(--warn);
  }

  time {
    color: var(--mute);
    font-weight: 400;
  }

  @media (max-width: 47.4375em) {
    section {
      margin-top: 12px;
    }
  }
</style>
