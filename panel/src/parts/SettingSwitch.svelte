<script lang="ts">
  import SettingField from "./SettingField.svelte";

  let { key, hint }: { key: "normalize" | "autoplay"; hint?: string } = $props();
</script>

<SettingField {key} {hint}>
  {#snippet control({ field, id, about })}
    <button
      {id}
      class={["pill", field.value && "on"]}
      role="switch"
      aria-checked={field.value === true}
      aria-describedby={about}
      disabled={field.value === null}
      onclick={() => field.set(!field.value)}>{field.value ? "Açık" : "Kapalı"}</button
    >
  {/snippet}
</SettingField>

<style>
  .pill {
    min-width: 84px;
  }
</style>
