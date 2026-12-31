<script lang="ts">
  import { asks } from "../lib/asks.svelte";
  import { copy } from "../lib/copy";
  import { live } from "../lib/live.svelte";
  import { addressOf, daysOf, filterIn, LEVELS, TOPICS } from "../lib/log";
  import type { Entry, Filter, Level, Topic } from "../lib/log";
  import { logbook } from "../lib/logbook.svelte";
  import { linesOf, songBeside, songIn } from "../lib/logtext";
  import { now } from "../lib/now.svelte";
  import { go, hrefOf, route } from "../lib/route.svelte";
  import { say } from "../lib/toasts.svelte";
  import Failure from "../parts/Failure.svelte";
  import FindField from "../parts/FindField.svelte";
  import LogRow from "../parts/LogRow.svelte";

  const AT_TOP = 4; // px
  const NEAR = "800px"; // from the end of the list, where the next page is loaded

  const filter = $derived(filterIn(route.query));
  const isFiltered = $derived(filter.level !== "info" || !!filter.topic || !!filter.q);
  $effect(() => logbook.open(filter, live.changes.events));
  $effect(() => logbook.hear(live.events));

  const { entries, fresh } = $derived(logbook);
  /** The titles of songs by `op`: not every event of a song has it. */
  const titles = $derived.by(() => {
    const items = [...(live.queue ?? []), ...(live.player?.current ? [live.player.current] : [])];
    const found = new Map(items.map(({ id, track }) => [id, track.title]));
    for (const entry of entries) {
      const track = songIn(entry);
      if (entry.op && track) found.set(entry.op, track.title);
    }
    return found;
  });

  function choose(change: Partial<Filter>) {
    go(hrefOf("logs", addressOf({ ...filter, ...change })), true);
  }

  let page: HTMLElement;
  let end = $state<HTMLElement>();
  let isNearEnd = $state(false);
  const scroller = () => page.closest("main")!;

  // While the top is in sight the list goes on by itself. Else nothing moves under the finger.
  $effect(() => {
    const main = scroller();
    const look = () => logbook.follow(main.scrollTop <= AT_TOP);
    look();
    main.addEventListener("scroll", look, { passive: true });
    return () => main.removeEventListener("scroll", look);
  });

  $effect(() => {
    if (!end) return;
    const observer = new IntersectionObserver(
      ([last]) => (isNearEnd = last?.isIntersecting ?? false),
      { root: scroller(), rootMargin: `0px 0px ${NEAR} 0px` },
    );
    observer.observe(end);
    return () => {
      observer.disconnect();
      isNearEnd = false;
    };
  });
  // Also again if the end is still near after a page came.
  $effect(() => {
    if (isNearEnd && !logbook.isBusy && entries.length) logbook.older();
  });

  function showNew() {
    scroller().scrollTop = 0;
    logbook.follow(true);
    page.focus({ preventScroll: true }); // the button goes away
  }

  function open(entry: Entry) {
    asks.steps = { op: entry.op, event: entry };
  }

  async function copyShown() {
    const count = entries.length;
    say((await copy(linesOf(entries))) ? `${count} satır kopyalandı.` : "Kopyalanamadı.");
  }
</script>

<div bind:this={page} class="logs" tabindex="-1">
  <header>
    <h1>Loglar</h1>
    <button
      class="quiet"
      disabled={!entries.length}
      title="Görünen satırları metin olarak kopyalar"
      onclick={copyShown}>Kopyala</button
    >
  </header>
  <div class="filters">
    <select
      class="pill"
      aria-label="Düzey"
      title="Düzey"
      value={filter.level}
      onchange={(event) => choose({ level: event.currentTarget.value as Level })}
    >
      {#each Object.entries(LEVELS) as [level, { choice }] (level)}
        <option value={level}>{choice}</option>
      {/each}
    </select>
    <select
      class="pill"
      aria-label="Konu"
      title="Konu"
      value={filter.topic ?? ""}
      onchange={(event) => choose({ topic: (event.currentTarget.value || null) as Topic | null })}
    >
      <option value="">Bütün konular</option>
      {#each Object.entries(TOPICS) as [topic, { label }] (topic)}
        <option value={topic}>{label}</option>
      {/each}
    </select>
  </div>
  <FindField label="Loglarda ara" value={filter.q} least={2} onfind={(q) => choose({ q })} />

  <!-- Without their number: it grows while somebody reads. -->
  <p class="unseen" role="status">
    {#if logbook.failure !== null}{:else if !logbook.isLoaded}Yükleniyor
    {:else if entries.length}Kayıtlar yüklendi{:else}Kayıt yok{/if}
  </p>
  {#if fresh}
    <div class="new"><button class="pill on" onclick={showNew}>{fresh} yeni</button></div>
  {/if}

  {#if logbook.gapFailure !== null}
    <p>Yeni kayıtlar eksik olabilir.</p>
    <Failure text={logbook.gapFailure} onretry={() => logbook.fill()} />
  {/if}

  {#if entries.length && logbook.isLoaded}
    {#each daysOf(entries, now.today) as { day, entries: ofDay } (day)}
      <h2 class="mute">{day}</h2>
      <ol>
        {#each ofDay as entry (entry.key)}
          <li>
            <LogRow {entry} song={songBeside(entry, titles)} onopen={() => open(entry)} />
          </li>
        {/each}
      </ol>
    {/each}
    <div bind:this={end} class="end">
      {#if logbook.failure !== null}
        <Failure text={logbook.failure} onretry={() => logbook.again()} />
      {:else if logbook.hasMore && logbook.isFull}
        <p>Daha eski kayıtlar için ara ya da konu ve düzey seç.</p>
      {:else if logbook.hasMore}
        <p>Daha eskiler yükleniyor.</p>
      {:else}
        <p>Daha eski kayıt yok.</p>
      {/if}
    </div>
  {:else if logbook.failure !== null}
    <Failure text={logbook.failure} onretry={() => logbook.again()} />
  {:else if !logbook.isLoaded}
    <p aria-hidden="true">Yükleniyor.</p>
  {:else if isFiltered}
    <p>Bu süzgeçle kayıt bulunamadı. Başka bir düzey, konu ya da kelime dene.</p>
  {:else}
    <p>Henüz kayıt yok. Bot bir şey yapınca burada görünür.</p>
  {/if}
</div>

<style>
  .logs {
    outline: none;
  }

  header {
    display: flex;
    gap: var(--gap);
    align-items: center;
    justify-content: space-between;
  }

  .filters {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 4px;
  }

  select {
    max-width: 100%;
    border: 0;
    text-overflow: ellipsis;
    cursor: pointer;
  }

  /* The list that opens is drawn by the system. */
  option {
    background: var(--bg);
    color: var(--ink);
  }

  h2 {
    margin: 14px 0 2px;
  }

  h2::first-letter {
    text-transform: uppercase;
  }

  p {
    margin-top: 6px;
    color: var(--mute);
  }

  /* Takes no room, or the rows would move when it comes. */
  .new {
    position: sticky;
    top: 0;
    z-index: 1;
    display: flex;
    justify-content: center;
    height: 0;
  }

  .end {
    min-height: 44px;
    padding-top: 6px;
  }
</style>
