<script lang="ts">
  import { asks } from "../lib/asks.svelte";
  import { screen } from "../lib/screen.svelte";
  import AddToList from "./AddToList.svelte";
  import Dialog from "./Dialog.svelte";
  import NameList, { WAYS } from "./NameList.svelte";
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

<style>
  .quiet {
    margin-top: 10px;
  }
</style>
