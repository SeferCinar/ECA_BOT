<script lang="ts">
  import { Draft } from "../lib/draft.svelte";
  import { inputOf, settings, type Field } from "../lib/settings.svelte";
  import SettingField from "./SettingField.svelte";

  type Key = "leave_after" | "log_days" | "timezone" | "leave_message";

  interface Props {
    key: Key;
    hint?: string;
    /** What a number counts. */
    unit?: string;
    /** For more than a line: Enter saves all the same, with Shift it begins another line. */
    isLong?: boolean;
    proposals?: string[];
  }

  /** A number or a text. It is saved on Enter, or when the field is left. */
  let { key, hint, unit, isLong = false, proposals = [] }: Props = $props();

  const draft = new Draft();
  const bounds = $derived(settings.answer?.bounds[key]);
  const shownIn = (field: Field<Key>) => field.unsaved ?? `${field.value ?? ""}`;

  const shared = (id: string, about: string) =>
    ({ id, "aria-describedby": about, autocomplete: "off", enterkeyhint: "done" }) as const;

  /** `unsaved`: what to try again if nothing else was typed. */
  function save(field: Field<Key>, unsaved: string | null = null) {
    const text = draft.finish(shownIn(field)) ?? unsaved;
    if (text !== null) void field.set(inputOf(text, settings.answer?.values[key]));
  }

  function press(event: KeyboardEvent, field: Field<Key>) {
    if (event.isComposing) return;
    if (event.key === "Escape") {
      draft.drop();
      field.restore();
    }
    if (event.key !== "Enter" || (isLong && event.shiftKey)) return;
    event.preventDefault();
    save(field, field.unsaved);
  }

  /** A field that is taken away gets its "blur" while it is still there: that is no wish. */
  async function leave(input: HTMLElement, field: Field<Key>) {
    await Promise.resolve();
    if (input.isConnected) save(field);
  }
</script>

<SettingField {key} {hint} isWide={isLong}>
  {#snippet control({ field, id, about })}
    {#if isLong}
      <textarea
        {...shared(id, about)}
        class="field"
        rows="2"
        value={draft.text ?? shownIn(field)}
        oninput={(event) => draft.type(event.currentTarget.value, shownIn(field))}
        onkeydown={(event) => press(event, field)}
        onblur={(event) => leave(event.currentTarget, field)}
      ></textarea>
    {:else}
      <input
        {...shared(id, about)}
        class={["field", unit && "number"]}
        inputmode={unit ? "numeric" : "text"}
        autocapitalize="off"
        spellcheck="false"
        list={proposals.length ? `${id}-list` : undefined}
        value={draft.text ?? shownIn(field)}
        oninput={(event) => draft.type(event.currentTarget.value, shownIn(field))}
        onkeydown={(event) => press(event, field)}
        onblur={(event) => leave(event.currentTarget, field)}
      />
      {#if unit}
        <span class="mute digits">
          {unit}{#if bounds}, {bounds.min}-{bounds.max}{/if}
        </span>
      {/if}
      {#if proposals.length}
        <datalist id="{id}-list">
          {#each proposals as proposal (proposal)}<option value={proposal}></option>{/each}
        </datalist>
      {/if}
    {/if}
  {/snippet}
</SettingField>

<style>
  .number {
    width: 76px;
    text-align: center;
  }

  span {
    flex: none;
  }

  textarea {
    max-height: 220px;
    padding-block: 9px;
    field-sizing: content; /* as high as its text, where the browser can do that */
    line-height: 1.4;
    resize: vertical;
  }
</style>
