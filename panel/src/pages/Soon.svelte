<script lang="ts">
  import { PAGES, route } from "../lib/route.svelte";
</script>

<!-- For the pages that do not exist yet. -->
<h1>{PAGES[route.page]}</h1>
<p>Bu sayfa henüz yok.</p>

<style>
  p {
    margin-top: 6px;
    color: var(--mute);
  }
</style>
