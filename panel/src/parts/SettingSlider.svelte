<script lang="ts">
  import { live } from "../lib/live.svelte";
  import { settings } from "../lib/settings.svelte";
  import SettingField from "./SettingField.svelte";
  import Slider from "./Slider.svelte";

  interface Props {
    key: "crossfade";
    hint?: string;
    /** What a value means, and the same in words for screen readers. */
    textOf: (value: number) => string;
    saidOf: (value: number) => string;
  }

  let { key, hint, textOf, saidOf }: Props = $props();

  const max = $derived(settings.answer?.bounds[key]?.max ?? 0);
  let held = $state<number | null>(null); // while it is dragged
</script>

<SettingField {key} {hint}>
  {#snippet control({ field, id, name })}
    <Slider
      {id}
      label={name}
      value={Number(field.value ?? 0)}
      {max}
      disabled={field.value === null}
      textOf={saidOf}
      of={live.guild}
      onrelease={(value) => field.set(value)}
      bind:held
    />
    <span class="digits">{textOf(held ?? Number(field.value ?? 0))}</span>
  {/snippet}
</SettingField>

<style>
  span {
    flex: none;
    width: 2.75rem;
    font-size: var(--small);
  }
</style>
