import { expect, test } from "vitest";
import { merge } from "./log";
import { detailsOf, gapsOf, linesOf, songBeside, songIn } from "./logtext";
import { eventOf, itemOf } from "./testing";

const { track } = itemOf("a");
const failed = eventOf({
  ts: new Date(2026, 11, 27, 22, 43, 5, 120).getTime() / 1000,
  level: "warning",
  kind: "track_failed",
  op: "0123456789abcdef",
  message: "🔒 **Açılamadı**, `cookies.txt`\nyok",
  data: { track, error: "HTTP Error 403", reason: null },
});

test("the song of an event", () => {
  expect(songIn(failed)?.title).toBe("Şarkı a");
  expect(songIn(eventOf({ data: { track: "Şarkı a" } }))).toBeNull();
  expect(songIn(eventOf())).toBeNull();
});

test("the song is only named beside a message without it", () => {
  const titles = new Map([["x", "Uzak Liman"]]);
  expect(songBeside(failed, titles)).toBe("Şarkı a");
  expect(songBeside({ ...failed, message: "🎵 Şimdi çalıyor: Şarkı a" }, titles)).toBe("");
  expect(songBeside(eventOf({ op: "x", message: "YouTube işi bitti" }), titles)).toBe("Uzak Liman");
  expect(songBeside(eventOf({ op: "y" }), titles)).toBe("");
});

test("details are words, without what is empty and without the song", () => {
  const event = eventOf({
    kind: "command",
    data: { ...failed.data, seconds: 0.8, autoplay: false, names: ["a", "b"], odd: { x: 1 } },
  });
  expect(detailsOf(event)).toEqual([
    ["Olay", "command"],
    ["Hata", "HTTP Error 403"],
    ["Süre", "0,8 sn"],
    ["Autoplay", "hayır"],
    ["Adlar", "a, b"],
    ["odd", '{"x":1}'],
  ]);
});

test("details are in Turkish, without numbers of people and what the message says", () => {
  const ids = { requester_id: 1, user_id: 2, by_id: 3 };
  const said = { action: "skip", name: "resolve", key: "volume", value: 65, song: "yt:a" };
  const words = (data: object) =>
    detailsOf(eventOf({ data: { ...ids, ...said, ...data } })).slice(1);
  expect(words({ reason: "skipped", via: "card", by_name: "Ali" })).toEqual([
    ["Neden", "geçildi"],
    ["Nereden", "Discord'daki kart"],
    ["Geçen", "Ali"],
  ]);
  expect(words({ kind: "bot_check", change: "rename", file: "no login" })).toEqual([
    ["Hata türü", "bot doğrulaması isteniyor"],
    ["Değişiklik", "yeniden adlandırma"],
    ["Dosya", "oturum açılmamış"],
  ]);
  // A text of the bot, and what only a newer one knows.
  expect(words({ reason: "❌ Olmaz", via: "constructor" })).toEqual([
    ["Neden", "❌ Olmaz"],
    ["Nereden", "constructor"],
  ]);
});

test("the text for whoever fixes the bot, the oldest first", () => {
  const later = eventOf({ ts: failed.ts + 1, kind: "command", message: "🎮 Komut: skip" });
  expect(linesOf(merge([], [failed, later]))).toBe(
    "2026-12-27 22:43:05.120 warning track_failed 01234567 🔒 Açılamadı, cookies.txt yok" +
      " | şarkı: Şarkı a | hata: HTTP Error 403\n" +
      "2026-12-27 22:43:06.120 info command 🎮 Komut: skip",
  );
});

test("an error that the message has already is not written twice", () => {
  const event = eventOf({ message: "🎮 Komut: seek: ❌ Olmaz", data: { error: "❌ Olmaz" } });
  expect(linesOf(merge([], [event]))).toMatch(/Komut: seek: ❌ Olmaz$/);
});

test("the time since the step before", () => {
  const steps = [10, 10.04, 13, 75].map((ts) => eventOf({ ts }));
  expect(gapsOf(steps)).toEqual(["", "+0 sn", "+3 sn", "+1 dk 2 sn"]);
});
