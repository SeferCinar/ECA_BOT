// The lyrics of the song that plays, for whoever wants to see them.

import { get } from "./api";
import { live } from "./live.svelte";
import { Question } from "./question.svelte";
import type { Lyrics } from "./types";

const PAUSE = 1000; // ms that a song has to play: of those that are skipped nobody reads them

const question = new Question<{ key: string; lyrics: Lyrics }>();
let isOpen = $state(false);
let asked = $state<string | null>(null); // the song of the question
let isPressed = false; // just now, and nothing was asked since

export const lyrics = {
  /** Also remembered for the time that another page is open. */
  get isOpen() {
    return isOpen;
  },
  toggle(): void {
    isOpen = isPressed = !isOpen;
  },
  /** Null as long as they are not known. */
  of(key: string): Lyrics | null {
    return question.answer?.key === key ? question.answer.lyrics : null;
  },
  failureOf(key: string): string | null {
    return asked === key ? question.failure : null;
  },
  again: () => question.again(),
};

/** For an $effect of the page, with the current song. */
export function openLyrics(key: string | null): (() => void) | undefined {
  if (!isOpen || key === null) return;
  const path = live.path(`/lyrics?${new URLSearchParams({ key })}`);
  const ask = () => {
    asked = key;
    question.ask(key, async () => ({ key, lyrics: await get<Lyrics>(path) }));
  };
  const timer = setTimeout(ask, isPressed ? 0 : PAUSE);
  isPressed = false;
  return () => clearTimeout(timer);
}
