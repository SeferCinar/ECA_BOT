<script lang="ts">
  import { Draft } from "../lib/draft.svelte";
  import { inputOf, settings, type Field } from "../lib/settings.svelte";
  import SettingField from "./SettingField.svelte";

  type Key = "leave_after" | "log_days" | "timezone" | "leave_message" | "recap_time";

  interface Props {
    key: Key;
    hint?: string;
    /** What a number counts. */
    unit?: string;
    /** For more than a line: Enter saves all the same, with Shift it begins another line. */
    isLong?: boolean;
    /** A time of day. */
    isTime?: boolean;
    proposals?: string[];
  }

  /** A number or a text. It is saved on Enter, or when the field is left. */
  let { key, hint, unit, isLong = false, isTime = false, proposals = [] }: Props = $props();

  const draft = new Draft();
  let input = $state<HTMLElement>();
  const bounds = $derived(settings.answer?.bounds[key]);
  const shownIn = (field: Field<Key>) => field.unsaved ?? `${field.value ?? ""}`;

  const shared = (id: string, about: string) =>
    ({ id, "aria-describedby": about, autocomplete: "off", enterkeyhint: "done" }) as const;

  /** `unsaved`: what to try again if nothing else was typed. */
  function save(field: Field<Key>, unsaved: string | null = null) {
    const text = draft.finish(shownIn(field)) ?? unsaved;
    if (text === null) return;
    const value = inputOf(text, settings.answer?.values[key], isTime);
    if (value !== null) void field.set(value);
  }

  function press(event: KeyboardEvent, field: Field<Key>) {
    if (event.isComposing) return;
    if (event.key === "Escape") drop(field);
    if (event.key !== "Enter" || (isLong && event.shiftKey)) return;
    event.preventDefault();
    save(field, field.unsaved);
  }

  function drop(field: Field<Key>) {
    // The button for it goes away. On a phone the focus would open the keyboard: only if it had it.
    if (document.activeElement?.matches("[data-drop]")) input?.focus();
    draft.drop();
    field.restore();
  }

  /** A field that is taken away gets its "blur" while it is still there: that is no wish. Nor is
   * going to the button that drops the text. */
  async function leave({ relatedTarget }: FocusEvent, field: Field<Key>) {
    await Promise.resolve();
    const isDropping = relatedTarget instanceof Element && relatedTarget.matches("[data-drop]");
    if (input?.isConnected && !isDropping) save(field);
  }
</script>

<SettingField {key} {hint} isWide={isLong} ondrop={drop}>
  {#snippet control({ field, id, about })}
    {#if isLong}
      <textarea
        bind:this={input}
        {...shared(id, about)}
        class="field"
        rows="2"
        value={draft.text ?? shownIn(field)}
        oninput={(event) => draft.type(event.currentTarget.value, shownIn(field))}
        onkeydown={(event) => press(event, field)}
        onblur={(event) => leave(event, field)}
      ></textarea>
    {:else}
      <input
        bind:this={input}
        {...shared(id, about)}
        type={isTime ? "time" : "text"}
        class={["field", unit && "number", isTime && "time digits"]}
        inputmode={unit ? "numeric" : "text"}
        autocapitalize="off"
        spellcheck="false"
        list={proposals.length ? `${id}-list` : undefined}
        value={draft.text ?? shownIn(field)}
        oninput={(event) => draft.type(event.currentTarget.value, shownIn(field))}
        onkeydown={(event) => press(event, field)}
        onblur={(event) => leave(event, field)}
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
    width: 4.75rem;
    text-align: center;
  }

  .time {
    width: 9.5rem;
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
