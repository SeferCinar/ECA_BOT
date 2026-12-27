// The log of the bot: what the server has stored, and what comes live.

import { dayOf } from "./format";
import type { LiveEvent, Stored } from "./types";

/** An event as the page shows it. */
export interface Entry extends LiveEvent {
  /** Null if it only came live: such events have none. */
  id: number | null;
  /** Names the row. It stays the same when a live event comes again as a stored one. */
  key: string;
}

// --- One list ---

/** Both kinds of events in one list, the newest first. What is stored is not there a second time
 * because it also came live. `stored` has the newest first, `live` last. */
export function merge(stored: Stored[], live: LiveEvent[]): Entry[] {
  const unstored = leftOver(stored, live).reverse();
  const all: Entry[] = [
    ...unstored.map((event) => ({ ...event, id: null, key: "" })),
    ...stored.map((event) => ({ ...event, key: "" })),
  ];
  // Those of the same time stay in this order: what came live is the latest.
  all.sort((a, b) => b.ts - a.ts);
  const seen = new Map<string, number>();
  // Counted from the oldest, so that no key changes when another one comes.
  for (let index = all.length - 1; index >= 0; index--) {
    const look = lookOf(all[index]!);
    const nth = seen.get(look) ?? 0;
    seen.set(look, nth + 1);
    all[index]!.key = `${look} ${nth}`;
  }
  return all;
}

/** Those of `live` that are not in `stored`. Events can be equal and still be two, so if there are
 * more of them than were stored, the rest is left over. */
export function leftOver(stored: Stored[], live: LiveEvent[]): LiveEvent[] {
  const counts = new Map<string, number>();
  for (const event of stored) counts.set(lookOf(event), (counts.get(lookOf(event)) ?? 0) + 1);
  return live.filter((event) => {
    const count = counts.get(lookOf(event)) ?? 0;
    counts.set(lookOf(event), count - 1);
    return count <= 0;
  });
}

/** Whether both are the same event: one of them can have been stored since. */
export function isSame(one: LiveEvent, other: LiveEvent): boolean {
  return lookOf(one) === lookOf(other);
}

function lookOf({ ts, kind, message }: LiveEvent): string {
  return `${ts} ${kind} ${message}`;
}

// --- The filter ---

/** The levels of the server. Each one includes those after it. */
export const LEVELS = {
  debug: { name: "Ayrıntı", choice: "Ayrıntı ve üstü" },
  info: { name: "Bilgi", choice: "Bilgi ve üstü" },
  warning: { name: "Uyarı", choice: "Uyarı ve hatalar" },
  error: { name: "Hata", choice: "Yalnızca hatalar" },
};
export type Level = keyof typeof LEVELS;

/** What events are about, in the order of the menu. Every kind that the bot emits is in one of
 * them; log.test.ts reads the sources of the bot to check that. */
export const TOPICS = {
  play: {
    label: "Çalma",
    kinds: [
      "track_added",
      "track_preparing",
      "track_started",
      "track_retry",
      "track_resumed",
      "track_failed",
      "play_ended",
      "playback_halted",
      "playback_returned",
      "autoplay_failed",
    ],
  },
  youtube: {
    label: "YouTube",
    kinds: [
      "youtube_job_started",
      "youtube_job_finished",
      "youtube_job_failed",
      "youtube_auth_problem",
      "youtube_alert",
      "youtube_recovered",
      "youtube_news_posted",
      "youtube_news_withdrawn",
      "cookies_changed",
      "worker_restarted",
    ],
  },
  voice: {
    label: "Ses kanalı",
    kinds: ["voice_reconnecting", "voice_lost", "leave_wanted", "left_idle", "return_skipped"],
  },
  commands: { label: "Komutlar", kinds: ["command", "setting_changed"] },
  lists: { label: "Listeler", kinds: ["playlist_changed", "track_saved", "save_failed"] },
  bot: {
    label: "Bot",
    kinds: [
      "discord_unreachable",
      "notice_not_sent",
      "queues_unreadable",
      "database_replaced",
      "v1_imported",
    ],
  },
};
export type Topic = keyof typeof TOPICS;

/** Only tells the server that the state changed: it is neither stored nor sent as an event. */
export const NOT_IN_LOG = ["player_changed"];

const LEAST = 2; // characters: one alone is in nearly every event

export interface Filter {
  level: Level;
  /** Null: all. */
  topic: Topic | null;
  q: string;
}

/** The filter that an address means. What nobody knows in it counts as not there. */
export function filterIn(query: URLSearchParams): Filter {
  const [level, topic] = [query.get("level") ?? "", query.get("topic") ?? ""];
  const q = query.get("q")?.trim() ?? "";
  return {
    level: Object.hasOwn(LEVELS, level) ? (level as Level) : "info",
    topic: Object.hasOwn(TOPICS, topic) ? (topic as Topic) : null,
    q: [...q].length < LEAST ? "" : q,
  };
}

/** For hrefOf("logs", ...). */
export function addressOf({ level, topic, q }: Filter): Record<string, string> {
  return { ...(level !== "info" && { level }), ...(topic && { topic }), ...(q && { q }) };
}

/** For GET /events. */
export function queryOf({ level, topic, q }: Filter): URLSearchParams {
  const query = new URLSearchParams({ level, ...(q && { q }) });
  for (const kind of kindsOf(topic)) query.append("kind", kind);
  return query;
}

export function kindsOf(topic: Topic | null): string[] {
  return topic ? TOPICS[topic].kinds : [];
}

/** One that only a newer bot knows is about the bot. */
export function topicOf(kind: string): Topic {
  const topics = Object.keys(TOPICS) as Topic[];
  return topics.find((topic) => TOPICS[topic].kinds.includes(kind)) ?? "bot";
}

/** Whether the server would give this event for the filter: live ones come all. */
export function fits(event: LiveEvent, { level, topic, q }: Filter): boolean {
  const levels = Object.keys(LEVELS);
  const isTooLow = levels.indexOf(event.level) < levels.indexOf(level);
  if (isTooLow && levels.includes(event.level)) return false;
  if (topic && topicOf(event.kind) !== topic) return false;
  return !q || fold(event.message).includes(fold(q));
}

/** As fold() in eca_bot/core/texts.py: "ŞARKI", "şarkı" and "sarki" are the same. */
function fold(text: string): string {
  const plain = text.normalize("NFKD").replace(/[\u0300-\u036f]/g, "");
  return plain.toLowerCase().replaceAll("ß", "ss").replaceAll("ς", "σ").replaceAll("ı", "i");
}

// --- Days ---

/** The entries day by day, in their order. */
export function daysOf(entries: Entry[], now = Date.now()): { day: string; entries: Entry[] }[] {
  const days: { day: string; entries: Entry[] }[] = [];
  for (const entry of entries) {
    const day = dayOf(entry.ts * 1000, now);
    if (days.at(-1)?.day !== day) days.push({ day, entries: [] });
    days.at(-1)!.entries.push(entry);
  }
  return days;
}
