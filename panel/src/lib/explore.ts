// YouTube Music. It is asked rarely: what is here stays while the panel is open.

import { untrack } from "svelte";
import { ApiError, get, send } from "./api";
import { live } from "./live.svelte";
import { Question } from "./question.svelte";
import { fail } from "./toasts.svelte";
import type { Card, Collection, Section, Shelf, Track } from "./types";

/** What can be searched for, as the server knows it (KINDS in eca_bot/web/api_library.py). */
export const KINDS = { songs: "Şarkılar", albums: "Albümler", playlists: "Listeler" };
export type Kind = keyof typeof KINDS;

export function kindIn(query: URLSearchParams): Kind {
  const kind = query.get("kind") ?? "";
  return Object.hasOwn(KINDS, kind) ? (kind as Kind) : "songs";
}

const NOTHING =
  "YouTube Music boş bir sayfa gönderdi. Tekrar dene ya da yukarıdan bir şarkı ara.";
const MOST_FILES = 5;
const FILES_PATIENCE = 5; // seconds; the folder is on the bot's own disk

export const home = new Question<{ sections: Section[] }>();
export const picks = new Question<{ shelves: Shelf[] }>();
export const found = new Question<{ cards: Card[] }>();
export const files = new Question<{ names: string[] }>();
export const collection = new Question<Collection>();

export function openHome(): void {
  home.ask("home", async () => {
    const answer = await get<{ sections: Section[] }>(live.path("/explore/home"));
    // As a failure it is told, can be tried again, and is not kept.
    if (!answer.sections.some((section) => section.cards.length)) throw new ApiError(NOTHING);
    return answer;
  });
}

/** The bot makes other ones each day, so a panel that stays open asks again on the next. */
export function openPicks(): void {
  const path = live.path("/explore/picks");
  picks.ask(path, () => get(path), new Date().toDateString());
}

/** Have other ones made now. */
export async function renewPicks(): Promise<void> {
  const { guild } = live;
  try {
    const answer = await send<{ shelves: Shelf[] }>(live.path("/explore/picks/renew"));
    if (guild === live.guild) picks.amend(() => answer, true);
  } catch (error) {
    fail(error);
  }
}

export function search(q: string, kind: Kind): void {
  const query = new URLSearchParams({ q, kind });
  found.ask(`${query}`, () => get(live.path(`/explore/search?${query}`)));
}

/** Own files with these words in their names. */
export function searchFiles(q: string): void {
  const query = new URLSearchParams({ q });
  // A file can have come since the last time. If one comes now, the page stays as it is.
  const state = untrack(() => live.changes.library);
  files.ask(`${state} ${query}`, () => get(live.path(`/library?${query}`), FILES_PATIENCE));
}

export function openCollection(ref: string): void {
  const query = new URLSearchParams({ ref });
  collection.ask(ref, () => get(live.path(`/explore/collection?${query}`)));
}

export function nameOf({ title }: Collection): string {
  return title || "Adsız liste";
}

/** The first files as songs. Only their names are known. */
export function songsOf(names: string[], most = MOST_FILES): Track[] {
  return names.slice(0, most).map((name) => ({
    key: `file:${name}`,
    title: name.replace(/\.[^.]+$/, "") || name,
    artist: "",
    duration: null,
    thumbnail: "",
    link: "",
    source: "file",
  }));
}
