<script lang="ts" generics="K extends SettingKey">
  import { untrack, type Snippet } from "svelte";
  import { live } from "../lib/live.svelte";
  import { fieldOf, settings, type Field } from "../lib/settings.svelte";
  import type { SettingKey } from "../lib/types";
  import Text from "./Text.svelte";

  interface Props {
    /** Which setting. It stays the same as long as the row is there. */
    key: K;
    /** Only if the name does not say it all. */
    hint?: string;
    /** The control needs a line of its own. */
    isWide?: boolean;
    /** Shows what is saved in place of a text that was not. */
    ondrop?: (field: Field<K>) => void;
    /** `about` is for aria-describedby. */
    control: Snippet<[{ field: Field<K>; id: string; name: string; about: string }]>;
  }

  /** A setting with its name, what changes it, and what became of the last change. */
  let { key, hint = "", isWide = false, ondrop, control }: Props = $props();

  const field = untrack(() => fieldOf(key));
  $effect(() => field.watch());
  $effect(() => field.settle());

  const name = $derived(settings.answer?.names[key] ?? "");
  const isShared = $derived(
    (live.boot?.guilds.length ?? 0) > 1 && settings.answer?.of_the_bot.includes(key),
  );
  const id = $derived(`setting-${key}`);
</script>

<div class={["row", isWide && "wide"]}>
  <div class="words">
    <label for={id}>{name}</label>
    <span class="mute" role="status">
      {#if field.step === "saving"}kaydediliyor{:else if field.step === "saved"}kaydedildi
      {:else if field.unsaved !== null}kaydedilmedi{/if}
    </span>
    <div id="{id}-about">
      {#if hint}<p class="mute">{hint}</p>{/if}
      {#if isShared}<p class="mute">Bütün sunucular için geçerli.</p>{/if}
      {#if field.failure !== null}
        <p class="failure" role="alert"><Text text={field.failure} /></p>
      {/if}
    </div>
    {#if ondrop && field.unsaved !== null}
      <!-- mousedown: the field would be left by it, and what is typed there sent. -->
      <button
        class="quiet"
        data-drop
        onmousedown={(event) => event.preventDefault()}
        onclick={() => ondrop(field)}>Vazgeç</button
      >
    {/if}
  </div>
  <div class="control">{@render control({ field, id, name, about: `${id}-about` })}</div>
</div>

<style>
  .row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 280px);
    gap: 6px 24px;
    align-items: center;
    min-height: 48px;
    padding: 6px 0;
  }

  .wide {
    grid-template-columns: minmax(0, 1fr);
  }

  label {
    margin-inline-end: 6px;
    font-weight: 500;
  }

  p {
    overflow-wrap: anywhere;
  }

  .failure {
    color: var(--bad);
    font-size: var(--small);
  }

  .control {
    display: flex;
    gap: 10px;
    align-items: center;
    justify-content: flex-end;
    min-width: 0;
  }

  @media (max-width: 47.4375em) {
    .row {
      grid-template-columns: minmax(0, 1fr);
      padding: 10px 0;
    }

    .control {
      justify-content: flex-start;
    }
  }
</style>
