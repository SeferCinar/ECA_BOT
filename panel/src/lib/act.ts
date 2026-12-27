// The commands of the player, as eca_bot/web/api_player.py knows them (FIELDS).

import { send } from "./api";
import { live } from "./live.svelte";
import { fail } from "./toasts.svelte";
import type { Loop } from "./types";

interface Actions {
  skip: void;
  previous: void;
  pause: void;
  resume: void;
  stop: void;
  shuffle: void;
  clear: void;
  /** "90" is a place in the song, "+15" and "-10" count from where it is. */
  seek: { to: string };
  remove: { item_id: string };
  move: { item_id: string; before: string | null };
  volume: { level: number };
  loop: { mode: Loop };
  filter: { name: string | null };
  crossfade: { seconds: number };
  normalize: { on: boolean };
  autoplay: { on: boolean };
}

/** Have the player do something. What came of it, the live state shows; if nothing did, a
 * message says why. Returns whether it worked. */
export async function act<A extends keyof Actions>(
  action: A,
  ...[body]: Actions[A] extends object ? [Actions[A]] : []
): Promise<boolean> {
  try {
    await send(live.path(`/do/${action}`), body);
    return true;
  } catch (error) {
    fail(error);
    return false;
  }
}
