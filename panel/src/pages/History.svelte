<script lang="ts">
  import { whenOf } from "../lib/format";
  import { heard, openHistory, pageIn } from "../lib/history.svelte";
  import { now } from "../lib/now.svelte";
  import { go, hrefOf, route } from "../lib/route.svelte";
  import Failure from "../parts/Failure.svelte";
  import FindField from "../parts/FindField.svelte";
  import SongList from "../parts/SongList.svelte";
  import Waiting from "../parts/Waiting.svelte";

  const PAGE_SIZE = 10; // as the server has it, for the placeholders

  const q = $derived(route.query.get("q")?.trim() ?? "");
  $effect(() => openHistory(q, pageIn(route.query)));

  const answer = $derived(heard.answer);
  const songs = $derived(answer?.songs ?? []);
  const notes = $derived(
    songs.map(({ requester, ended_at }) => ({
      when: whenOf(ended_at * 1000, now.today),
      who: requester,
    })),
  );

  const hrefOfPage = (page: number) =>
    hrefOf("history", { ...(q && { q }), ...(page > 1 && { page: `${page}` }) });

  function find(q: string) {
    go(hrefOf("history", q ? { q } : {}), true);
  }
</script>

<h1>Geçmiş</h1>
<FindField label="Çalınan şarkılarda ara" value={q} onfind={find} />

<p class="unseen" role="status">
  {#if heard.failure !== null}{:else if !answer}Yükleniyor
  {:else if songs.length}Sayfa {answer.page}/{answer.pages}{:else}Şarkı yok{/if}
</p>
<div class="songs">
  {#if heard.failure !== null}
    <Failure text={heard.failure} onretry={() => heard.again()} />
  {:else if !answer}
    <Waiting of="songs" count={PAGE_SIZE} />
  {:else if songs.length}
    <SongList songs={songs.map((song) => song.track)} {notes} />
  {:else if q}
    <p class="mute" dir="auto">“{q}” için bir şey bulunamadı. Daha kısa ya da başka bir ad dene.</p>
  {:else}
    <p class="mute">Henüz şarkı çalınmadı. Çalınanlar burada görünür, tek tıkla yeniden eklenir.</p>
  {/if}
</div>

{#if answer && answer.pages > 1}
  <nav aria-label="Geçmişin sayfaları">
    {#if answer.page > 1}
      <a class="pill" href={hrefOfPage(answer.page - 1)}>Daha yeni</a>
    {/if}
    <span class="mute digits">Sayfa {answer.page}/{answer.pages}</span>
    {#if answer.page < answer.pages}
      <a class="pill" href={hrefOfPage(answer.page + 1)}>Daha eski</a>
    {/if}
  </nav>
{/if}

<style>
  p {
    overflow-wrap: anywhere;
  }

  nav {
    display: grid;
    grid-template-columns: 1fr auto 1fr;
    gap: var(--gap);
    align-items: center;
    max-width: 420px;
    margin-top: 14px;
  }

  .pill:first-child {
    justify-self: start;
  }

  .digits {
    grid-column: 2;
  }

  .pill:last-child {
    grid-column: 3;
    justify-self: end;
  }

  @media (max-width: 47.4375em) {
    .songs {
      --row: 4.75rem; /* when and who are a line of their own */
    }
  }
</style>
