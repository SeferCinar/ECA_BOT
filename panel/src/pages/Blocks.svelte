<script lang="ts">
  import { blocks } from "../lib/marks.svelte";
  import { PAGES } from "../lib/route.svelte";
  import MarkedSongs from "../parts/MarkedSongs.svelte";
</script>

<h1>{PAGES.blocks}</h1>
<MarkedSongs of={blocks}>
  {#snippet empty()}
    Burada şarkı yok. Bir şarkının menüsünden “Autoplay'de çalma”yı seçersen autoplay onu bir daha
    sıraya koymaz, sen yine ekleyebilirsin.
  {/snippet}
</MarkedSongs>
