// Where a song is, and when the next ones begin. All moments are Date.now().

import type { Item, Jobs, PlayerView } from "./types";

const MIN_FADED = 30; // seconds; shorter songs do not fade, as in eca_bot/player/player.py

/** Seconds into the current song. Counted from when the state came, so a tab that slept is right
 * as soon as it wakes up. */
export function positionAt(player: PlayerView, receivedAt: number, now: number): number {
  if (player.state !== "playing") return player.position;
  const passed = Math.max(0, now - receivedAt) / 1000;
  const end = player.current?.track.duration ?? Infinity;
  return Math.min(player.position + passed * player.rate, end);
}

/** When each song of the queue will begin, null where nobody can know. */
export function startTimes(
  player: PlayerView,
  queue: Item[],
  receivedAt: number,
  now: number,
): (number | null)[] {
  let last = player.current?.track.duration ?? null;
  if (player.state !== "playing" || player.loop === "song" || last === null) {
    return queue.map(() => null);
  }
  // At the end of the song before.
  let end: number | null = now + toWait(last - positionAt(player, receivedAt, now), player);
  return queue.map(({ track: { duration } }) => {
    if (end === null) return null;
    const isFaded = Math.min(last ?? Infinity, duration ?? Infinity) >= MIN_FADED;
    const start = Math.max(now, end - (isFaded ? player.crossfade * 1000 : 0));
    end = duration === null ? null : start + toWait(duration, player);
    last = duration;
    return start;
  });
}

/** Milliseconds until the next day begins, where this browser is. */
export function untilTomorrow(now: number): number {
  return new Date(now).setHours(24, 0, 0, 0) - now;
}

const LATE = 250; // ms: rather too late than too early

/** Calls `tell` now and whenever a day begins, by a clock that is `ahead` milliseconds of the one
 * of this device, until the function that it gives is called. */
export function eachDay(tell: () => void, ahead: number): () => void {
  let timer: ReturnType<typeof setTimeout>;
  // Anew each time: when it is over, it can still be the same day, as clocks are set.
  const look = () => {
    tell();
    timer = setTimeout(look, untilTomorrow(Date.now() + ahead) + LATE);
  };
  look();
  return () => clearTimeout(timer);
}

/** Milliseconds that this many seconds of a song take. */
function toWait(seconds: number, player: PlayerView): number {
  return (seconds / player.rate) * 1000;
}

/** Whether anything on the page changes with time alone: the place in the song, or for how long a
 * song has been loading or a job running. */
export function needsClock(status: string, player: PlayerView | null, jobs: Jobs | null): boolean {
  if (player?.state === "playing") return true;
  if (status !== "open") return false; // how the rest goes on, nobody knows then
  return player?.state === "preparing" || !!jobs?.running.length;
}
