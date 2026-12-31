// The weekly and the monthly recap: a look at them, and sending one now.

import { SvelteSet } from "svelte/reactivity";
import { get, send } from "./api";
import { live } from "./live.svelte";
import { Question } from "./question.svelte";
import { fail, say } from "./toasts.svelte";
import type { Recap } from "./types";

export const RECAPS = {
  weekly: "Haftalık özet",
  monthly: "Aylık özet",
};
export type RecapKind = keyof typeof RECAPS;

/** What would be sent now. Null: no song was played. */
export const recap = new Question<{ recap: Recap | null }>();
let looks = 0;

/** Each time it can have become another one. */
export function openRecap(kind: RecapKind): void {
  recap.ask(`${++looks}`, () => get(live.path(`/recaps?kind=${kind}`)));
}

const going = new SvelteSet<string>();
const nameOf = (kind: RecapKind) => `${live.guild} ${kind}`;

export function isGoing(kind: RecapKind): boolean {
  return going.has(nameOf(kind));
}

/** Returns whether it is in the channel now. */
export async function sendRecap(kind: RecapKind): Promise<boolean> {
  const name = nameOf(kind);
  if (going.has(name)) return false;
  going.add(name);
  try {
    await send(live.path("/recaps/send"), { kind });
    say(`${RECAPS[kind]} gönderildi.`);
    return true;
  } catch (error) {
    fail(error);
    return false;
  } finally {
    going.delete(name);
  }
}
