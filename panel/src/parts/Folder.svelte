<script lang="ts">
  import { songsOf } from "../lib/explore";
  import { files, folder, openFolder, STEP } from "../lib/folder.svelte";
  import Failure from "./Failure.svelte";
  import FindField from "./FindField.svelte";
  import SongList from "./SongList.svelte";
  import Waiting from "./Waiting.svelte";

  /** The files of the music folder. */

  $effect(openFolder);
  const names = $derived(files.answer?.names ?? []);
</script>

<h2>Müzik klasörü</h2>
<FindField label="Dosya ara" value={folder.q} onfind={(q) => folder.find(q)} />

<p class="unseen" role="status">
  {#if files.failure !== null}{:else if files.isOpen}Yükleniyor
  {:else if names.length}{names.length} dosya{:else}Dosya yok{/if}
</p>
{#if files.failure !== null}
  <Failure text={files.failure} onretry={() => files.again()} />
{:else if files.isOpen}
  <Waiting of="songs" count={8} />
{:else if names.length}
  <SongList songs={songsOf(names, folder.most)} />
  {#if names.length > folder.most}
    <button class="pill" onclick={() => (folder.most += STEP)}>
      Daha fazla göster ({names.length - folder.most})
    </button>
  {/if}
{:else if folder.q}
  <p class="mute" dir="auto">“{folder.q}” adında dosya yok. Daha kısa bir ad dene.</p>
{:else}
  <p class="mute">
    Klasörde müzik dosyası yok. Kuyruktaki bir şarkının menüsünden “MP3 kaydet”i seçince burada
    görünür.
  </p>
{/if}

<style>
  p {
    overflow-wrap: anywhere;
  }

  .pill {
    margin-top: 10px;
  }
</style>
