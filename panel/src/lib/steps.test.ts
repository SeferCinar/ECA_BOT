import { expect, test } from "vitest";
import { merge } from "./log";
import { doingNow, stepsOf } from "./steps";
import { eventOf } from "./testing";

const at = (ts: number, kind: string, data = {}, message = "") =>
  eventOf({ ts, kind, data, message, op: "a" });
const texts = (events: ReturnType<typeof at>[], isOver = false) =>
  stepsOf(merge([], events), "tost istedi", isOver).map(({ text }) => text);

const ASKED = at(1, "track_added");
const PREPARING = at(2, "track_preparing");
const SEARCHING = at(3, "youtube_job_started", { name: "resolve" });
const FOUND = at(4, "youtube_job_finished", { name: "resolve", seconds: 2.84 });
const STARTED = at(5, "track_started");

test("a song that plays", () => {
  const events = [ASKED, PREPARING, SEARCHING, FOUND, STARTED, at(6, "command")];
  expect(texts(events)).toEqual(["tost istedi", "Bulundu, 2,8 sn sürdü", "Çalmaya başladı"]);
});

test("a song that failed twice", () => {
  const failed = (ts: number) => at(ts, "youtube_job_failed", { name: "resolve", seconds: 0.8 });
  const reason = at(8, "track_failed", {}, "🔒 Bu içerik açılamıyor.");
  const events = [ASKED, PREPARING, SEARCHING, failed(4), at(5, "track_retry"), failed(7), reason];
  const steps = stepsOf(merge([], [...events, at(9, "play_ended")]), "tost istedi", true);
  expect(steps.map(({ text, isBad }) => [text, isBad])).toEqual([
    ["tost istedi", false],
    ["Bulunamadı, 0,8 sn sürdü", true],
    ["Açılamadı, bir kez daha denendi", true],
    ["Bulunamadı, 0,8 sn sürdü", true],
    ["🔒 Bu içerik açılamıyor.", true],
  ]);
});

test("in a loop only the last time counts, and who wanted it", () => {
  const again = [at(9, "play_ended"), at(10, "track_preparing"), at(11, "track_started")];
  const events = [ASKED, FOUND, STARTED, ...again];
  expect(texts(events)).toEqual(["tost istedi", "Çalmaya başladı"]);
  expect(texts([...events, at(12, "track_failed", {}, "Olmadı"), at(13, "play_ended")], true)).toEqual(
    ["tost istedi", "Çalmaya başladı", "Olmadı"],
  );
});

test("what a song waits for, and since when", () => {
  const now = (...events: ReturnType<typeof at>[]) => doingNow(merge([], events));
  expect(now()).toEqual({ text: "Hazırlanıyor", since: null });
  expect(now(ASKED, PREPARING)).toEqual({ text: "Hazırlanıyor", since: 2 });
  expect(now(ASKED, PREPARING, SEARCHING)).toEqual({ text: "YouTube'da aranıyor", since: 3 });
  expect(now(PREPARING, SEARCHING, FOUND)).toEqual({ text: "Ses yükleniyor", since: 4 });
  // Its audio broke off, for which there is no event.
  expect(now(PREPARING, FOUND, STARTED)).toEqual({ text: "Ses yeniden yükleniyor", since: null });
  expect(now(FOUND, STARTED, at(9, "youtube_job_started")).since).toBe(9);
  // Found while it was waiting in the queue; whoever presses a button does not change that.
  expect(now({ ...FOUND, ts: 1 }, PREPARING, at(6, "command"))).toEqual({ text: "Ses yükleniyor", since: 2 });
});
