<script lang="ts">
  import type { Option } from "../lib/settings.svelte";
  import SettingField from "./SettingField.svelte";

  interface Props {
    key: "leave_channel" | "card_channel" | "alert_channel" | "alert_user";
    hint?: string;
    /** What it means if nothing is chosen. */
    none: string;
    options: (chosen: string | null) => Option[];
  }

  let { key, hint, none, options }: Props = $props();
</script>

<SettingField {key} {hint}>
  {#snippet control({ field, id, about })}
    <select
      {id}
      class="pill"
      aria-describedby={about}
      value={field.value ?? ""}
      onchange={(event) => field.set(event.currentTarget.value || null)}
    >
      <option value="">{none}</option>
      {#each options(field.value) as { id, label, isOff } (id)}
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

  /* The list that opens is drawn by the system. */
  option {
    background: var(--bg);
    color: var(--ink);
  }
</style>
