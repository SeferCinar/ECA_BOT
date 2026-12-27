<script lang="ts">
  import { asks } from "../lib/asks.svelte";
  import { screen } from "../lib/screen.svelte";
  import AddSource from "./AddSource.svelte";
  import AddToList from "./AddToList.svelte";
  import DropList from "./DropList.svelte";
  import Dialog from "./Dialog.svelte";
  import NameList, { WAYS } from "./NameList.svelte";
  import NewList from "./NewList.svelte";
  import RenameList from "./RenameList.svelte";
  import SongSteps from "./SongSteps.svelte";
  import VoicePicker from "./VoicePicker.svelte";

  $effect(() => asks.arrive());
</script>

<!-- The dialogs of lib/asks.svelte.ts. -->
<Dialog
  bind:open={() => asks.list !== null, (open) => open || (asks.list = null)}
  label="Listeye ekle"
  isSheet={screen.isPhone}
>
  {#if asks.list}<AddToList ask={asks.list} />{/if}
</Dialog>

<Dialog
  bind:open={() => asks.name !== null, (open) => open || (asks.name = null)}
  label={WAYS[asks.name?.way ?? "link"].title}
>
  {#if asks.name}<NameList ask={asks.name} />{/if}
</Dialog>

<Dialog
  bind:open={() => asks.voice !== null, (open) => open || (asks.voice = null)}
  label="Ses kanalı"
  isSheet={screen.isPhone}
>
  {#if asks.voice}<VoicePicker ask={asks.voice} />{/if}
  <button class="quiet" onclick={() => (asks.voice = null)}>Vazgeç</button>
</Dialog>

<Dialog
  bind:open={() => asks.create !== null, (open) => open || (asks.create = null)}
  label="Yeni liste"
>
  {#if asks.create}<NewList ask={asks.create} />{/if}
</Dialog>

<Dialog
  bind:open={() => asks.source !== null, (open) => open || (asks.source = null)}
  label="YouTube listesi ekle"
>
  {#if asks.source}<AddSource ask={asks.source} />{/if}
</Dialog>

<Dialog
  bind:open={() => asks.rename !== null, (open) => open || (asks.rename = null)}
  label="Listeyi yeniden adlandır"
>
  {#if asks.rename}<RenameList ask={asks.rename} />{/if}
</Dialog>

<Dialog
  bind:open={() => asks.drop !== null, (open) => open || (asks.drop = null)}
  label="Listeyi sil"
>
  {#if asks.drop}<DropList ask={asks.drop} />{/if}
</Dialog>

<Dialog
  bind:open={() => asks.steps !== null, (open) => open || (asks.steps = null)}
  label="Adımlar"
  isSheet={screen.isPhone}
  isWide
>
  {#if asks.steps}<SongSteps ask={asks.steps} />{/if}
</Dialog>

<style>
  .quiet {
    margin-top: 10px;
  }
</style>
