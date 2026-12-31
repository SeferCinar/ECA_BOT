<script lang="ts">
  import { asks } from "../lib/asks.svelte";
  import { collection, nameOf, openCollection } from "../lib/explore";
  import { route } from "../lib/route.svelte";
  import { addLink } from "../lib/songs";
  import Failure from "../parts/Failure.svelte";
  import SongList from "../parts/SongList.svelte";
  import Waiting from "../parts/Waiting.svelte";

  const ref = $derived(route.query.get("ref") ?? "");
  $effect(() => openCollection(ref));
  const list = $derived(collection.answer);

  let isAdding = $state(false);

  async function add(event: MouseEvent) {
    if (!list || event.detail > 1) return; // a double click means it once
    isAdding = true;
    await addLink(list.link, true);
    isAdding = false;
  }

  function askName(way: "link" | "import") {
    if (list) asks.name = { list, way };
  }
</script>

<p class="unseen" role="status">
  {#if list}<bdi>{nameOf(list)}</bdi>, {list.songs.length} şarkı
  {:else if collection.isOpen}Yükleniyor{/if}
</p>
{#if collection.failure !== null}
  <h1>Liste açılamadı</h1>
  <Failure text={collection.failure} onretry={() => collection.again()} />
{:else if list && !list.songs.length}
  <h1 dir="auto">{nameOf(list)}</h1>
  <p class="mute">Bu listede çalınabilecek şarkı yok. Başka bir liste seç.</p>
{:else}
  {#if list}
    <h1 dir="auto">{nameOf(list)}</h1>
    <p class="mute">
      {#if list.cut}Liste daha uzun, yalnızca ilk {list.songs.length} şarkısı alınır.
      {:else}{list.songs.length} şarkı{/if}
    </p>
  {:else}
    <h1 class="wait">Yükleniyor</h1>
    <p class="mute">&nbsp;</p>
  {/if}
  <div class="ways">
    <button class="pill on" disabled={!list || isAdding} onclick={add}>Kuyruğa ekle</button>
    <button class="pill" disabled={!list} onclick={() => askName("link")}>Bağla</button>
    <button class="pill" disabled={!list} onclick={() => askName("import")}>
      Kayıtlı listeye aktar
    </button>
  </div>
  {#if list}<SongList songs={list.songs} />{:else}<Waiting of="songs" count={8} />{/if}
{/if}

<style>
  .wait {
    color: var(--mute);
  }

  .ways {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin: 14px 0 10px;
  }
</style>
