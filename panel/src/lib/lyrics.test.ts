import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { live } from "./live.svelte";
import { lyrics, openLyrics } from "./lyrics.svelte";
import { json } from "./testing";

const fetch = vi.fn(async (address: string) => {
  const key = new URL(address, "http://x").searchParams.get("key")!;
  if (broken) return json({ error: "❌ Şu an olmadı" }, 400);
  return json(key === "yt:none" ? { none: "🔍 Yok" } : { text: `la ${key}`, source: "Kaynak" });
});
const asked = () =>
  fetch.mock.calls.map(([address]) => new URL(address, "http://x").searchParams.get("key"));
let broken: boolean;
let stop: (() => void) | undefined;

/** What the $effect of the page does when the song or the switch is another one. */
function run(key: string | null): void {
  stop?.();
  stop = openLyrics(key);
}
const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", fetch);
  fetch.mockClear();
  broken = false;
  live.guild = "1";
});
afterEach(() => {
  stop?.();
  stop = undefined;
  if (lyrics.isOpen) lyrics.toggle();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("nobody asks as long as they are closed", async () => {
  run("yt:a1");
  await pass(5000);
  expect(asked()).toEqual([]);
});

test("they come at once when somebody opens them", async () => {
  run("yt:a2");
  lyrics.toggle();
  run("yt:a2");
  await pass(0);
  expect(asked()).toEqual(["yt:a2"]);
  expect(lyrics.of("yt:a2")).toEqual({ text: "la yt:a2", source: "Kaynak" });
});

test("those of the song before are not shown under the next one", async () => {
  lyrics.toggle();
  run("yt:b1");
  await pass(0);
  run("yt:b2");
  expect(lyrics.of("yt:b2")).toBeNull();
  await pass(1000);
  expect(lyrics.of("yt:b2")).toMatchObject({ text: "la yt:b2" });
  expect(lyrics.of("yt:b1")).toBeNull();
});

test("of songs that are skipped quickly only the last one is asked for", async () => {
  lyrics.toggle();
  run("yt:c1");
  await pass(0);
  for (const key of ["yt:c2", "yt:c3", "yt:c4"]) {
    run(key);
    await pass(300);
  }
  await pass(1000);
  expect(asked()).toEqual(["yt:c1", "yt:c4"]);
});

test("whoever leaves the page and comes back finds them as they were", async () => {
  lyrics.toggle();
  run("yt:d");
  await pass(0);
  stop?.();
  stop = undefined;
  await pass(5000);
  expect(lyrics.isOpen).toBe(true);
  run("yt:d");
  expect(lyrics.of("yt:d")).toMatchObject({ text: "la yt:d" });
  await pass(2000);
  expect(asked()).toEqual(["yt:d"]);
});

test("a song without lyrics is an answer, for which nobody asks again", async () => {
  lyrics.toggle();
  run("yt:none");
  await pass(0);
  expect(lyrics.of("yt:none")).toEqual({ none: "🔍 Yok" });
  expect(lyrics.failureOf("yt:none")).toBeNull();
});

test("what failed can be tried again", async () => {
  broken = true;
  lyrics.toggle();
  run("yt:e");
  await pass(0);
  expect(lyrics.failureOf("yt:e")).toBe("❌ Şu an olmadı");
  expect(lyrics.failureOf("yt:other")).toBeNull();
  broken = false;
  lyrics.again();
  await pass(0);
  expect(lyrics.failureOf("yt:e")).toBeNull();
  expect(lyrics.of("yt:e")).toMatchObject({ text: "la yt:e" });
});

test("nothing plays, nothing is asked", async () => {
  lyrics.toggle();
  run(null);
  await pass(5000);
  expect(asked()).toEqual([]);
});
