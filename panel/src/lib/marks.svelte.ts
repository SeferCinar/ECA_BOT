// The songs that this server likes, and those that autoplay leaves out.

import { SvelteMap } from "svelte/reactivity";
import { nameIn } from "./added";
import { get, send } from "./api";
import { live } from "./live.svelte";
import { Question } from "./question.svelte";
import { fail, say } from "./toasts.svelte";
import type { Change, Track } from "./types";

/** One of the two lists. A change shows at once, and is taken back if the bot refuses it. */
class Marks {
  readonly question = new Question<{ guild: string; songs: Track[] }>();
  readonly #kind: Extract<Change, "favorites" | "blocks">;
  readonly #texts: { on: string; off: string };
  readonly #songs = $derived(
    this.question.answer?.guild === live.guild ? this.question.answer.songs : null,
  );
  readonly #keys = $derived(new Set(this.#songs?.map((song) => song.key)));
  /** What was asked for and is not answered yet, by server and song. */
  readonly #wishes = new SvelteMap<string, boolean>();
  readonly #sending = new Map<string, Promise<boolean>>();

  constructor(kind: "favorites" | "blocks", texts: { on: string; off: string }) {
    this.#kind = kind;
    this.#texts = texts;
  }

  /** The songs, the newest first. Null as long as they are not known. */
  get shown(): Track[] | null {
    return this.#songs?.filter((song) => this.has(song)) ?? null;
  }

  has(track: Track): boolean {
    return this.#wishes.get(idOf(track)) ?? this.#keys.has(track.key);
  }

  ask(): void {
    const { guild } = live;
    if (guild === "0") return;
    const path = live.path(`/${this.#kind}`);
    const fetch = async () => ({ guild, songs: (await get<{ songs: Track[] }>(path)).songs });
    this.question.ask(guild, fetch, live.changes[this.#kind]);
  }

  /** Returns whether it is as wanted in the end. */
  set(track: Track, on: boolean): Promise<boolean> {
    const id = idOf(track);
    const before = this.has(track);
    this.#wishes.set(id, on);
    const running = this.#sending.get(id);
    if (running) return running; // it goes on with the last wish
    const work = this.#send(track, id, before).finally(() => {
      this.#wishes.delete(id);
      this.#sending.delete(id);
    });
    this.#sending.set(id, work);
    return work;
  }

  /** One request after the other, until the song is as it was wanted last. */
  async #send(track: Track, id: string, isOn: boolean): Promise<boolean> {
    const { guild } = live;
    const path = live.path(`/${this.#kind}`);
    try {
      for (let on = !isOn; on !== isOn; on = this.#wishes.get(id)!) {
        await send(`${path}/${on ? "add" : "remove"}`, { key: track.key });
        isOn = on;
        this.#amend(guild, track, on);
      }
    } catch (error) {
      fail(error);
      return false;
    }
    say(`${nameIn(track.title)} ${isOn ? this.#texts.on : this.#texts.off}`);
    return true;
  }

  #amend(guild: string, track: Track, on: boolean): void {
    this.question.amend((answer) => {
      if (answer.guild !== guild) return answer;
      const others = answer.songs.filter((song) => song.key !== track.key);
      return { guild, songs: on ? [track, ...others] : others };
    });
  }
}

const idOf = (track: Track) => `${live.guild} ${track.key}`;

/** The favorites of all, not those that people keep for themselves in Discord. */
export const favorites = new Marks("favorites", {
  on: "ortak favorilere eklendi.",
  off: "ortak favorilerden çıkarıldı.",
});
export const blocks = new Marks("blocks", {
  on: "artık autoplay'de çalmayacak.",
  off: "autoplay'de yine çalabilir.",
});

/** For an $effect: it runs again when something changed. */
export function openMarks(): void {
  favorites.ask();
  blocks.ask();
}

export const marks = {
  isFavorite: (track: Track) => favorites.has(track),
  isBlocked: (track: Track) => blocks.has(track),
};

export const setFavorite = (track: Track, on: boolean) => favorites.set(track, on);
export const setBlocked = (track: Track, on: boolean) => blocks.set(track, on);
