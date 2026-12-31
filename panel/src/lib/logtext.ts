// Events of the log in words.

import { spanOf } from "./format";
import type { Entry } from "./log";
import { pieces } from "./markup";
import type { LiveEvent, Track } from "./types";

/** What the fields of `data` are called. The others go by their own name. */
const NAMES: Record<string, string> = {
  error: "Hata",
  reason: "Neden",
  kind: "Hata türü",
  seconds: "Süre",
  listened: "Dinlenen",
  position: "Kaldığı yer",
  youtube: "YouTube'a soruldu",
  via: "Nereden",
  user_name: "Kim",
  requester_name: "Ekleyen",
  by_name: "Geçen",
  autoplay: "Autoplay",
  count: "Şarkı sayısı",
  songs: "Şarkı sayısı",
  playlists: "Liste sayısı",
  plays: "Çalma sayısı",
  missing: "Bulunamayan",
  playlist: "Liste",
  old_name: "Eski adı",
  change: "Değişiklik",
  channel: "Kanal",
  minutes: "Dakika",
  file: "Dosya",
  names: "Adlar",
  about: "Konu",
  told: "Haber verildi",
};
/** Numbers and keys that say nothing to people, and what the message has in better words. */
const HIDDEN = [
  "requester_id",
  "user_id",
  "by_id",
  "song",
  "action",
  "name",
  "key",
  "value",
  "upload",
  "on",
  "recap",
];

const PROBLEMS = {
  cookies: "çerezler geçersiz",
  bot_check: "bot doğrulaması isteniyor",
  blocked: "istekler engelleniyor",
  timeout: "zamanında yanıt gelmedi",
};
/** The values that the bot has for some fields. The others are texts already. */
const VALUES: Record<string, Record<string, string>> = {
  reason: {
    ...PROBLEMS,
    crash: "beklenmedik şekilde kapandı",
    ended: "bitti",
    skipped: "geçildi",
    failed: "çalınamadı",
    stopped: "durduruldu",
    back: "önceki şarkıya dönüldü",
  },
  kind: {
    ...PROBLEMS,
    unavailable: "içerik açılamıyor",
    network: "bağlanılamadı",
    file_missing: "dosya artık yok",
    file_unreadable: "müzik klasörü okunamıyor",
    other: "bilinmiyor",
  },
  via: {
    discord: "Discord",
    card: "Discord'daki kart",
    web: "Panel",
    system: "Bot kendisi",
  },
  change: {
    create: "oluşturma",
    link: "bağlama",
    import: "aktarma",
    add: "ekleme",
    remove: "çıkarma",
    move: "taşıma",
    rename: "yeniden adlandırma",
    delete: "silme",
  },
  file: {
    usable: "kullanılabilir",
    "no login": "oturum açılmamış",
    useless: "kullanılamaz",
    missing: "yok",
  },
  about: {
    youtube_alert: "YouTube sorunu",
    youtube_recovered: "sorunun çözülmesi",
    cookies_changed: "çerez dosyası",
  },
};
const SPANS = ["seconds", "listened", "position"];

/** The song that the event itself names. */
export function songIn(event: LiveEvent): Track | null {
  const { track } = event.data;
  const isSong = typeof track === "object" && track !== null && "title" in track && "key" in track;
  return isSong ? (track as Track) : null;
}

/** The title to show beside the message, or "" if the message has it or nobody knows it. `titles`:
 * of the songs that are known, by `op`. */
export function songBeside(event: LiveEvent, titles: ReadonlyMap<string, string>): string {
  const title = songIn(event)?.title ?? titles.get(event.op ?? "") ?? "";
  return event.message.includes(title) ? "" : title;
}

/** What else is known about the event: names and values, without the song. */
export function detailsOf(event: LiveEvent): [string, string][] {
  const fields = Object.entries(event.data)
    .filter(([name, value]) => value !== null && value !== "" && !HIDDEN.includes(name))
    .filter(([name]) => name !== "track" || !songIn(event))
    .map(([name, value]): [string, string] => [NAMES[name] ?? name, wordsOf(name, value)]);
  return [["Olay", event.kind], ...fields];
}

function wordsOf(name: string, value: unknown): string {
  if (typeof value === "string") {
    const words = VALUES[name] ?? {};
    return Object.hasOwn(words, value) ? words[value]! : value;
  }
  if (typeof value === "boolean") return value ? "evet" : "hayır";
  if (typeof value === "number" && SPANS.includes(name)) return spanOf(value);
  if (Array.isArray(value)) return value.map((part) => wordsOf("", part)).join(", ");
  return JSON.stringify(value);
}

/** The time that passed before each event since the one before it. The oldest is the first. */
export function gapsOf(events: LiveEvent[]): string[] {
  return events.map(({ ts }, index) => {
    const before = events[index - 1];
    return before ? `+${spanOf(ts - before.ts)}` : "";
  });
}

/** For whoever fixes the bot: one line for each entry, the oldest first. */
export function linesOf(entries: Entry[]): string {
  return entries.map(lineOf).reverse().join("\n");
}

function lineOf(entry: Entry): string {
  const { ts, level, kind, op, data } = entry;
  const parts = [plain(entry.message)];
  const song = songBeside(entry, new Map());
  if (song) parts.push(`şarkı: ${song}`);
  const { error } = data;
  if (typeof error === "string" && !entry.message.includes(error)) parts.push(`hata: ${error}`);
  const text = parts.join(" | ").replace(/\s+/g, " ");
  return [stampOf(ts * 1000), level, kind, op?.slice(0, 8), text].filter(Boolean).join(" ");
}

function plain(message: string): string {
  return pieces(message)
    .map(({ text }) => text)
    .join("");
}

/** "2026-12-27 22:43:05.120", where this browser is, like the times on the page. */
function stampOf(moment: number): string {
  const date = new Date(moment);
  const local = new Date(moment - date.getTimezoneOffset() * 60_000);
  return local.toISOString().replace("T", " ").replace("Z", "");
}
