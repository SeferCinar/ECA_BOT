<script lang="ts">
  import { renameList } from "../lib/answers";
  import { asks, type AskRename } from "../lib/asks.svelte";
  import NameForm from "./NameForm.svelte";

  /** Gives the open list another name. For the inside of a dialog. */
  let { ask }: { ask: AskRename } = $props();
</script>

<h2>Listeyi yeniden adlandır</h2>
<NameForm
  label="Yeni ad"
  proposal={ask.name}
  action="Yeniden adlandır"
  isFirst
  onname={(name) => renameList(ask, name)}
  oncancel={() => asks.end(ask)}
/>
