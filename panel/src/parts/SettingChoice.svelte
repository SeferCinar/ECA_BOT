<script lang="ts">
  import { choiceOf, settings, type Option } from "../lib/settings.svelte";
  import SettingField from "./SettingField.svelte";

  interface Props {
    key:
      | "leave_channel"
      | "card_channel"
      | "recap_channel"
      | "weekly_day"
      | "monthly_day"
      | "alert_channel"
      | "alert_user";
    hint?: string;
    /** What it means if nothing is chosen. Without it something always is. */
    none?: string;
    options: (chosen: string | null) => Option[];
    /** It makes no difference now. */
    isOff?: boolean;
  }

  let { key, hint, none, options, isOff = false }: Props = $props();
  const textOf = (value: string | number | null) => (value === null ? null : `${value}`);
</script>

<SettingField {key} {hint}>
  {#snippet control({ field, id, about })}
    <select
      {id}
      class="pill"
      aria-describedby={about}
      value={textOf(field.value) ?? ""}
      disabled={isOff}
      onchange={(event) =>
        field.set(choiceOf(event.currentTarget.value, settings.answer?.values[key]))}
    >
      {#if none}<option value="">{none}</option>{/if}
      {#each options(textOf(field.value)) as { id, label, isOff } (id)}
        <option value={id} disabled={isOff}>{label}</option>
      {/each}
    </select>
  {/snippet}
</SettingField>

<style>
  select {
    flex: 1;
    min-width: 0;
    border: 0;
    text-overflow: ellipsis;
    cursor: pointer;
  }

  select:disabled {
    cursor: default;
  }

  /* The list that opens is drawn by the system. */
  option {
    background: var(--bg);
    color: var(--ink);
  }
</style>
