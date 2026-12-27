// The songs that were played. The server gives them in pages, the latest first.

import { get } from "./api";
import { live } from "./live.svelte";
import { Question } from "./question.svelte";
import { route } from "./route.svelte";
import type { Heard } from "./types";

export const heard = new Question<{ page: number; pages: number; songs: Heard[] }>();

/** For an $effect: the first page is loaded again when a song has ended. The others stay as they
 * are, or their songs would move on under whoever reads them. */
export function openHistory(q: string, page: number): void {
  const query = new URLSearchParams({ q, page: `${page}` });
  const ended = live.events.findLast((event) => event.kind === "play_ended");
  const state = page === 1 ? `${live.changes.events} ${ended?.ts}` : "";
  // The step too: whoever opens the page anew wants to see what is there now.
  const about = `${live.guild} ${route.entry} ${query}`;
  heard.ask(about, () => get(live.path(`/history?${query}`)), state);
}

/** Which page the address means, from 1. */
export function pageIn(query: URLSearchParams): number {
  const text = query.get("page") ?? "";
  return /^[1-9]\d{0,5}$/.test(text) ? Number(text) : 1;
}
