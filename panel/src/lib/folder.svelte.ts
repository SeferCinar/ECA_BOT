// The music folder as a whole. lib/explore.ts looks into it for a search.

import { untrack } from "svelte";
import { get } from "./api";
import { live } from "./live.svelte";
import { Question } from "./question.svelte";

export const STEP = 50; // files that are shown at first, and how many more each time

export const files = new Question<{ names: string[] }>();

/** What is searched for and how many are shown. It outlives the page, for "back". */
class Folder {
  q = $state("");
  most = $state(STEP);

  find(q: string): void {
    this.q = q;
    this.most = STEP;
  }
}

export const folder = new Folder();

let asked = "";

/** For an $effect: the files are loaded again when there can be others, unless somebody has gone
 * further down in them. */
export function openFolder(): void {
  const query = `${new URLSearchParams({ q: folder.q })}`;
  const state = live.changes.library;
  const isFirst = untrack(() => folder.most) === STEP;
  if (query === asked && !isFirst && untrack(() => files.answer)) return;
  asked = query;
  files.ask(query, () => get(live.path(`/library?${query}`)), state);
}
