<script lang="ts">
  import { favorites } from "../lib/marks.svelte";
  import { PAGES } from "../lib/route.svelte";
  import { playFavorites } from "../lib/songs";
  import MarkedSongs from "../parts/MarkedSongs.svelte";

  let isBusy = $state(false);

  async function play(event: MouseEvent) {
    if (isBusy || event.detail > 1) return; // a double click means it once
    isBusy = true;
    await playFavorites();
    isBusy = false;
  }
</script>

<h1>{PAGES.favorites}</h1>
<p class="mute">Bu sunucudaki herkesin listesi. Discord'da ❤️ ile eklenenler kişiseldir, burada görünmez.</p>
<button class="pill on" disabled={isBusy || !favorites.shown?.length} onclick={play}>Çal</button>
<MarkedSongs of={favorites}>
  {#snippet empty()}
    Henüz ortak favori yok. Bir şarkının menüsünden “Favorilere ekle”yi seç.
  {/snippet}
</MarkedSongs>

<style>
  p {
    margin: 6px 0 14px;
  }

  button {
    margin-bottom: 10px;
  }
</style>
