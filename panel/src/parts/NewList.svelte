<script lang="ts">
  import { createList } from "../lib/answers";
  import { asks } from "../lib/asks.svelte";
  import NameForm from "./NameForm.svelte";

  /** Makes an empty list. For the inside of a dialog. */
  let { ask }: { ask: object } = $props();
</script>

<h2>Yeni liste</h2>
<NameForm
  label="Liste adı"
  action="Oluştur"
  isFirst
  onname={(name) => createList(ask, name)}
  oncancel={() => asks.end(ask)}
/>
