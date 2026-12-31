// The settings of the server that is shown, and changing them one by one.

import { get, send, Unanswered } from "./api";
import { live } from "./live.svelte";
import { Question } from "./question.svelte";
import { fail, textOf } from "./toasts.svelte";
import type { SettingKey, SettingsView, TextChannel, Values } from "./types";

/** The player has these too, and the Play page shows them from there. */
const OF_THE_PLAYER = ["volume", "crossfade", "normalize", "autoplay", "loop", "filter"] as const;
/** What is sent to these channels needs more than the right to write there. */
const EMBEDS: Partial<Record<SettingKey, string>> = { card_channel: "kart", recap_channel: "özet" };
const SETTLE = 300; // ms until the live state has what was just set, as in hold.svelte.ts
const SAVED = 2500; // ms for which "kaydedildi" is shown

export const settings = new Question<SettingsView>();
let doubts = $state(0); // goes up when the answer may be older than what is saved

/** For an $effect. What is there stays until the newer answer comes. */
export function openSettings(): void {
  // What can be chosen depends on Discord.
  const state = `${live.changes.settings} ${doubts} ${live.discord}`;
  settings.ask(live.guild, () => get(live.path("/settings")), state);
}

/** What is saved, null if it is not known yet. */
function savedOf<K extends SettingKey>(key: K): Values[K] | null {
  const isOfThePlayer = (OF_THE_PLAYER as readonly SettingKey[]).includes(key);
  const values: Partial<Values> | null | undefined = isOfThePlayer
    ? live.player
    : settings.answer?.values;
  return values?.[key] ?? null;
}

/** One setting of one server. There is one request at a time, so that no older value arrives
 * after a newer one. */
export class Field<K extends SettingKey = SettingKey> {
  step = $state<"saving" | "saved" | null>(null);
  /** Why the last change was not saved. */
  failure = $state<string | null>(null);
  /** The text that was not saved, if it is one that is too much to type again. */
  unsaved = $state<string | null>(null);

  /** What somebody wants it to be. Text can also be something that the server will refuse. */
  #wanted = $state.raw<{ value: Values[K] | string } | null>(null);
  #saving: Promise<void> | null = null;
  #timer: ReturnType<typeof setTimeout> | undefined;
  #rows = 0;
  /** What was sent, if nobody knows whether it was saved: there was no answer. */
  #doubtful = $state.raw<{ value: Values[K] | string } | null>(null);

  constructor(
    readonly guild: string,
    readonly key: K,
  ) {}

  /** What to show, null if it is not known yet. */
  get value(): Values[K] | string | null {
    if (this.#wanted) return this.#wanted.value;
    return this.guild === live.guild ? savedOf(this.key) : null;
  }

  /** Done when it is saved or refused. */
  set(value: Values[K] | string): Promise<void> {
    this.#forget();
    if (value === this.value) return this.#saving ?? Promise.resolve();
    clearTimeout(this.#timer);
    this.#wanted = { value };
    this.step = "saving";
    return (this.#saving ??= this.#save());
  }

  /** For the row that shows it. Without one a failure is told in a message. */
  watch(): () => void {
    this.#rows++;
    return () => {
      this.#rows--;
      if (this.unsaved === null) this.#forget();
    };
  }

  /** For an $effect of the row: a change without an answer may turn out to be saved. */
  settle(): void {
    if (this.#doubtful && this.#isSaved(this.#doubtful.value)) this.#forget();
  }

  /** Show what is saved in place of what was not. */
  restore(): void {
    if (this.unsaved !== null) this.#forget();
  }

  #isSaved(value: Values[K] | string): boolean {
    return this.guild === live.guild && savedOf(this.key) === value;
  }

  #forget(): void {
    this.failure = this.unsaved = this.#doubtful = null;
  }

  async #save(): Promise<void> {
    let sent;
    let error: unknown;
    do {
      sent = this.#wanted!;
      error = null;
      const known = live.changes.settings;
      try {
        const values = { [this.key]: sent.value };
        await send(`/guilds/${this.guild}/settings`, { values }, "PATCH");
        this.#keep(sent.value, known);
      } catch (failure) {
        error = failure;
      }
    } while (this.#wanted !== sent); // changed again meanwhile
    this.#saving = null;

    const isLost = error instanceof Unanswered;
    if (error && !(isLost && this.#isSaved(sent.value))) {
      this.#wanted = this.step = null;
      if (this.key === "leave_message") this.unsaved = `${sent.value}`;
      if (this.#rows || this.unsaved !== null) {
        this.failure = textOf(error);
        this.#doubtful = isLost ? sent : null;
      }
      if (!this.#rows) fail(error);
      return;
    }
    this.step = "saved";
    this.#timer = setTimeout(() => (this.step = null), SAVED);
    if (!(OF_THE_PLAYER as readonly SettingKey[]).includes(this.key)) this.#wanted = null;
    else setTimeout(() => this.#wanted === sent && (this.#wanted = null), SETTLE);
  }

  #keep(value: Values[K] | string, known: number): void {
    if (this.guild !== live.guild) return;
    settings.amend((view) => ({ ...view, values: { ...view.values, [this.key]: value } }));
    // Somebody else may have changed it after us, and that was shown already.
    if (known !== live.changes.settings) doubts++;
  }
}

const fields = new Map<string, Field>();

/** The same one each time: a change can still be on its way when the page is opened again. */
export function fieldOf<K extends SettingKey>(key: K): Field<K> {
  const name = `${live.guild} ${key}`;
  if (!fields.has(name)) fields.set(name, new Field(live.guild, key));
  return fields.get(name) as unknown as Field<K>;
}

/** What was typed, as a number if the setting is one. All else goes to the server as it is, which
 * tells what the setting can be. */
export function inputOf(text: string, saved: unknown): string | number;
/** Null: a time that is not complete, as the browser gives none then. All stays as it is. */
export function inputOf(text: string, saved: unknown, isTime: boolean): string | number | null;
export function inputOf(text: string, saved: unknown, isTime = false): string | number | null {
  const typed = text.trim();
  if (isTime && !typed) return null;
  return typeof saved === "number" && /^\d+$/.test(typed) ? Number(typed) : typed;
}

/** What was chosen from a list, null if that is nothing. */
export function choiceOf(id: string, saved: unknown): string | number | null {
  return id ? inputOf(id, saved) : null;
}

export interface Option {
  id: string;
  label: string;
  /** It cannot be chosen. */
  isOff: boolean;
}

/** The channels for a setting. One that was chosen but is not there any more comes first. */
export function optionsOf(
  channels: TextChannel[],
  key: SettingKey,
  chosen: string | null,
  isReached: boolean,
): Option[] {
  const options = channels.map(({ id, name, writable, embeds }) => {
    let why = "";
    if (!writable) why = " (bot buraya yazamıyor)";
    else if (!embeds && EMBEDS[key]) why = ` (bot buraya ${EMBEDS[key]} gönderemiyor)`;
    return { id, label: `#${name}${why}`, isOff: why !== "" };
  });
  if (chosen === null || options.some(({ id }) => id === chosen)) return options;
  const label = isReached ? "Seçilen kanal artık yok" : "Seçilen kanal şu an görünmüyor";
  return [{ id: chosen, label, isOff: true }, ...options];
}

/** The people for a setting. Who was chosen in Discord need not be among them. */
export function peopleOf(people: SettingsView["people"], chosen: string | null): Option[] {
  const options = people.map(({ id, name }) => ({ id, label: name, isOff: false }));
  if (chosen === null || people.some(({ id }) => id === chosen)) return options;
  return [{ id: chosen, label: "Discord'da seçilen kişi", isOff: false }, ...options];
}
