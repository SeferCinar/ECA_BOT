<script lang="ts">
  import { WEEKDAYS } from "../lib/charts";
  import { isGoing, openRecap, recap, RECAPS, sendRecap, type RecapKind } from "../lib/recaps.svelte";
  import { fieldOf, type Option } from "../lib/settings.svelte";
  import Dialog from "./Dialog.svelte";
  import RecapPreview from "./RecapPreview.svelte";
  import SettingChoice from "./SettingChoice.svelte";
  import SettingSwitch from "./SettingSwitch.svelte";
  import SettingText from "./SettingText.svelte";

  /** When recaps are sent and where to, a look at them, and sending one now. */
  let { channels }: { channels: (chosen: string | null) => Option[] } = $props();

  const daysOf = (names: string[], first: number) =>
    names.map((label, index) => ({ id: `${index + first}`, label, isOff: false }));
  const DAYS: Record<RecapKind, Option[]> = {
    weekly: daysOf(WEEKDAYS, 0),
    monthly: daysOf(
      Array.from({ length: 28 }, (_, index) => `Ayın ${index + 1}. günü`),
      1,
    ),
  };
  const KINDS: RecapKind[] = ["weekly", "monthly"];

  const hasChannel = $derived(fieldOf("recap_channel").value !== null);
  let looking = $state<RecapKind | null>(null);

  function look(kind: RecapKind) {
    openRecap(kind);
    looking = kind;
  }

  async function sendShown(kind: RecapKind) {
    if ((await sendRecap(kind)) && looking === kind) looking = null;
  }
</script>

{#snippet sending(kind: RecapKind, onsend: (kind: RecapKind) => void, about: string)}
  <button
    class="pill"
    aria-describedby={hasChannel ? undefined : about}
    disabled={!hasChannel || isGoing(kind)}
    onclick={() => onsend(kind)}>Şimdi gönder</button
  >
{/snippet}

<section aria-labelledby="recaps">
  <h2 id="recaps">Özetler</h2>
  {#if !hasChannel}
    <p class="warn" id="recaps-why">Kanal seçilmediği için özetler gönderilmiyor.</p>
  {/if}
  <SettingChoice key="recap_channel" none="Yok, özet gönderilmez" options={channels} />
  <SettingText key="recap_time" isTime />
  {#each KINDS as kind (kind)}
    <SettingSwitch key="{kind}_recap" />
    <SettingChoice
      key="{kind}_day"
      options={() => DAYS[kind]}
      isOff={fieldOf(`${kind}_recap`).value !== true}
    />
    <div class="now" role="group" aria-label={RECAPS[kind]}>
      <button class="pill" onclick={() => look(kind)}>Önizle</button>
      {@render sending(kind, (kind) => void sendRecap(kind), "recaps-why")}
    </div>
  {/each}
</section>

<Dialog
  bind:open={() => looking !== null, (open) => open || (looking = null)}
  label={RECAPS[looking ?? "weekly"]}
  isWide
>
  {#if looking}
    <RecapPreview />
    {#if recap.answer?.recap && !hasChannel}
      <p class="warn" id="recap-why">Göndermek için önce bir kanal seç.</p>
    {/if}
    <div class="now">
      <button class="quiet" onclick={() => (looking = null)}>Kapat</button>
      {#if recap.answer?.recap}{@render sending(looking, sendShown, "recap-why")}{/if}
    </div>
  {/if}
</Dialog>

<style>
  .warn {
    color: var(--warn);
  }

  .now {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
    justify-content: flex-end;
    padding: 6px 0 14px;
  }

  :global(dialog) .now {
    padding: 18px 0 0;
  }

  @media (max-width: 47.4375em) {
    section .now {
      justify-content: flex-start;
    }
  }
</style>
