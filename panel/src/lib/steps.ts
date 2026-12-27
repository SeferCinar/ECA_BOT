// What happened to one song so far, in few words. All of it is in the log.

import { spanOf } from "./format";
import type { Entry } from "./log";
import type { LiveEvent, PlayerView } from "./types";

export interface Step {
  key: string;
  /** In seconds, as in events. */
  ts: number;
  /** A text of the bot, see lib/markup.ts. */
  text: string;
  isBad: boolean;
}

type Words = (event: LiveEvent, asked: string) => [text: string, isBad?: boolean];

const STEPS: Record<string, Words> = {
  track_added: (_, asked) => [asked],
  youtube_job_finished: (event) => [`Bulundu${lasted(event)}`],
  youtube_job_failed: (event) => [`Bulunamadı${lasted(event)}`, true],
  track_retry: () => ["Açılamadı, bir kez daha denendi", true],
  track_started: () => ["Çalmaya başladı"],
  track_resumed: () => ["Ses kesildi, kaldığı yerden sürdürüldü", true],
  track_failed: ({ message }) => [message, true],
  playback_returned: () => ["Bot yeniden açıldı, şarkı sürdürüldü"],
};

/** The steps of the last time that the song was played, the oldest first. `events` are those of
 * the song, the newest first; `asked` says who wanted it, as
 * such a text too; `isOver`: it is not played any more. */
export function stepsOf(events: Entry[], asked: string, isOver: boolean): Step[] {
  const inOrder = events.toReversed();
  // In a loop the same song begins again and again. How it ended the time before is no news.
  const ends = inOrder.flatMap(({ kind }, index) => (kind === "play_ended" ? [index] : []));
  const start = (isOver ? ends.at(-2) : ends.at(-1)) ?? -1;
  const begin = inOrder.findIndex(({ kind }, index) => index > start && kind === "track_started");
  return inOrder.flatMap((event, index) => {
    const words = Object.hasOwn(STEPS, event.kind) ? STEPS[event.kind] : undefined;
    if (!words || (index < start && event.kind !== "track_added")) return [];
    // From then on they can be those of saving the song. If its audio breaks off, others tell.
    if (begin >= 0 && index > begin && event.kind.startsWith("youtube_job_")) return [];
    const [text, isBad = false] = words(event, asked);
    return [{ key: event.key, ts: event.ts, text, isBad }];
  });
}

/** If nothing plays because the last song could not be played: the event that told its end. The
 * last one is either the last that was `heard` or, after a lost connection, the last `stored`. */
export function failureIn(
  player: PlayerView | null,
  heard: LiveEvent | null,
  stored: LiveEvent | null,
): LiveEvent | null {
  if (player?.state !== "idle" || player.current) return null;
  const end = heard && stored && stored.ts > heard.ts ? stored : (heard ?? stored);
  return end?.data.reason === "failed" ? end : null;
}

/** What a song that is being prepared waits for, and since when (in seconds, null if unknown).
 * A song that hangs is seen here. */
export function doingNow(events: Entry[]): { text: string; since: number | null } {
  const last = events.find(({ kind }) => kind in WAITS);
  if (!last) return { text: "Hazırlanıyor", since: null };
  let text = WAITS[last.kind]!;
  // Its address can have been found while it was still in the queue.
  const isFound = events.some(({ kind }) => kind === "youtube_job_finished");
  if (last.kind === "track_preparing" && isFound) text = "Ses yükleniyor";
  return { text, since: text === AGAIN ? null : last.ts };
}

const AGAIN = "Ses yeniden yükleniyor";
const WAITS: Record<string, string> = {
  track_preparing: "Hazırlanıyor",
  track_retry: "Yeniden deneniyor",
  youtube_job_started: "YouTube'da aranıyor",
  youtube_job_failed: "Yeniden deneniyor",
  youtube_job_finished: "Ses yükleniyor",
  // It has played already, and its audio broke off. When that was, no event tells.
  track_started: AGAIN,
  track_resumed: AGAIN,
};

function lasted({ data }: LiveEvent): string {
  return typeof data.seconds === "number" ? `, ${spanOf(data.seconds)} sürdü` : "";
}
