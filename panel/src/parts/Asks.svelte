<script lang="ts">
  import { asks } from "../lib/asks.svelte";
  import { screen } from "../lib/screen.svelte";
  import AddToList from "./AddToList.svelte";
  import Dialog from "./Dialog.svelte";
  import VoicePicker from "./VoicePicker.svelte";

  const endSong = () => (asks.song = null);
  const endVoice = () => (asks.voice = null);
</script>

<!-- The dialogs of lib/asks.svelte.ts. -->
<Dialog
  bind:open={() => asks.song !== null, (open) => open || endSong()}
  label="Listeye ekle"
  isSheet={screen.isPhone}
>
  {#if asks.song}<AddToList track={asks.song} ondone={endSong} />{/if}
</Dialog>

<Dialog
  bind:open={() => asks.voice !== null, (open) => open || endVoice()}
  label="Ses kanalı"
  isSheet={screen.isPhone}
>
  {#if asks.voice}<VoicePicker why={asks.voice.why} ondone={endVoice} />{/if}
  <button class="quiet" onclick={endVoice}>Vazgeç</button>
</Dialog>

<style>
  .quiet {
    margin-top: 10px;
  }
</style>
