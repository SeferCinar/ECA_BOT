<script lang="ts">
  import { importedText, nameIn, type Imported } from "../lib/added";
  import { send } from "../lib/api";
  import { collection, openCollection } from "../lib/explore";
  import { live } from "../lib/live.svelte";
  import { route } from "../lib/route.svelte";
  import { addLink } from "../lib/songs";
  import { fail, say } from "../lib/toasts.svelte";
  import Dialog from "../parts/Dialog.svelte";
  import Failure from "../parts/Failure.svelte";
  import NameForm from "../parts/NameForm.svelte";
  import SongList from "../parts/SongList.svelte";
  import Waiting from "../parts/Waiting.svelte";

  const LONGEST_NAME = 60; // characters, MAX_NAME in eca_bot/core/playlists.py
  const WAYS = {
    link: {
      title: "Listeyi bağla",
      action: "Bağla",
      text: "Şarkılar YouTube'dan gelir: liste orada değişince burada da değişir.",
    },
    import: {
      title: "Kayıtlı listeye aktar",
      action: "Aktar",
      text: "Şarkılar kopyalanır. Bu adda kayıtlı bir liste varsa sonuna eklenir.",
    },
  };

  const ref = $derived(route.query.get("ref") ?? "");
  $effect(() => openCollection(ref));
  const list = $derived(collection.answer);
  const proposal = $derived([...(list?.title ?? "")].slice(0, LONGEST_NAME).join("").trim());

  let isAdding = $state(false);
  let isNaming = $state(false);
  let way = $state<keyof typeof WAYS>("link");

  async function add() {
    if (!list) return;
    isAdding = true;
    await addLink(list.link, true);
    isAdding = false;
  }

  function askName(chosen: keyof typeof WAYS) {
    way = chosen;
    isNaming = true;
  }

  async function keep(name: string) {
    if (!list) return;
    const body = { name, url: list.link };
    try {
      if (way === "link") {
        const done = await send<{ name: string }>(live.path("/playlists/link"), body);
        say(`${nameIn(done.name)} bağlandı. Çalınca YouTube'daki güncel şarkılar gelir.`);
      } else {
        say(importedText(await send<Imported>(live.path("/playlists/import"), body)));
      }
      isNaming = false;
    } catch (error) {
      fail(error);
    }
  }
</script>

{#if collection.failure !== null}
  <h1>Liste açılamadı</h1>
  <Failure text={collection.failure} onretry={() => collection.again()} />
{:else if list && !list.songs.length}
  <h1 dir="auto">{list.title || "Adsız liste"}</h1>
  <p class="mute">Bu listede çalınabilecek şarkı yok. Başka bir liste seç.</p>
{:else}
  {#if list}
    <h1 dir="auto">{list.title || "Adsız liste"}</h1>
    <p class="mute">
      {#if list.cut}Liste daha uzun, yalnızca ilk {list.songs.length} şarkısı alınır.
      {:else}{list.songs.length} şarkı{/if}
    </p>
  {:else}
    <h1 class="wait"><span role="status">Yükleniyor</span></h1>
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

<Dialog bind:open={isNaming} label={WAYS[way].title}>
  <h2>{WAYS[way].title}</h2>
  <p class="mute">{WAYS[way].text}</p>
  <NameForm
    label="Liste adı"
    {proposal}
    action={WAYS[way].action}
    isFirst
    onname={keep}
    oncancel={() => (isNaming = false)}
  />
</Dialog>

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
