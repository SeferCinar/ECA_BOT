import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { objectionTo, stateOf, Upload } from "./cookies.svelte";
import { live } from "./live.svelte";
import { go, hrefOf } from "./route.svelte";
import { eventOf, html, json, redirect, storedOf, stubHistory } from "./testing";
import { dismiss, toasts } from "./toasts.svelte";
import type { Cookies, Health, LiveEvent, Stored } from "./types";

const START = new Date(2026, 11, 27, 15, 0).getTime();
const file = new File(["geheim"], "cookies.txt");

let upload: Upload;
let answer: (response: Response | Error) => Promise<void>;
let log: Stored[] | null; // null: it cannot be asked
let sent: number;

const ended = (changes: Partial<LiveEvent> = {}) =>
  eventOf({ kind: "command", ts: START / 1000 + 5, data: { action: "cookies" }, ...changes });

beforeEach(() => {
  vi.useFakeTimers({ now: START });
  stubHistory();
  go(hrefOf("settings"));
  upload = new Upload();
  sent = 0;
  log = [];
  live.guild = "1";
  live.events = [];
  live.ahead = 0;
  vi.stubGlobal("fetch", (address: string) => {
    if (address.includes("/events?")) {
      return log ? Promise.resolve(json({ events: log })) : Promise.reject(new TypeError("cut"));
    }
    sent++;
    return new Promise<Response>((resolve, reject) => {
      answer = async (response) => {
        if (response instanceof Error) reject(response);
        else resolve(response);
        await vi.advanceTimersByTimeAsync(0);
      };
    });
  });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  for (const toast of toasts.shown) dismiss(toast.id);
});

test("the text of the server is the result, whatever it says", async () => {
  void upload.send(file);
  expect(upload.step).toBe("sending");
  await answer(json({ text: "🍪 Yeni çerez dosyası çalışmıyor" }));
  expect([upload.step, upload.result]).toEqual([
    null,
    { text: "🍪 Yeni çerez dosyası çalışmıyor", isRefused: false },
  ]);
  void upload.send(file);
  expect(upload.result).toBeNull();
  await answer(json({ error: "❌ Bu dosyada oturum yok" }, 400));
  expect(upload.result).toEqual({ text: "❌ Bu dosyada oturum yok", isRefused: true });
  expect(toasts.shown).toEqual([]);
});

test("there is one upload at a time", async () => {
  void upload.send(file);
  void upload.send(file);
  expect(sent).toBe(1);
  await answer(html(524));
  void upload.send(file);
  expect(sent).toBe(1);
});

test("a connection that was cut is no failure, the live state tells the end", async () => {
  for (const cut of [html(524), html(502), new TypeError("cut")]) {
    upload = new Upload();
    live.events = [ended({ ts: START / 1000 - 60 })]; // the upload before
    void upload.send(file);
    await answer(cut);
    upload.look();
    expect([upload.step, upload.result]).toEqual(["unsure", null]);
    live.events = [...live.events, ended()];
    upload.look();
    expect(upload.step).toBeNull();
    expect(upload.result).toMatchObject({ isRefused: false });
  }
});

test("why it was refused is told also after a cut", async () => {
  void upload.send(file);
  await answer(html(524));
  live.events = [ended({ data: { action: "cookies", error: "🍪 Eskisi kalıyor" } })];
  upload.look();
  expect(upload.result).toEqual({ text: "🍪 Eskisi kalıyor", isRefused: true });
});

test("other commands and jobs do not end it", async () => {
  void upload.send(file);
  await answer(html(524));
  live.events = [
    ended({ data: { action: "skip" } }),
    ended({ kind: "youtube_job_finished", data: { name: "check" } }),
  ];
  upload.look();
  expect(upload.step).toBe("unsure");
});

test("what happened while the panel heard nothing is in the log", async () => {
  log = null;
  void upload.send(file);
  await answer(new TypeError("cut"));
  expect(upload.step).toBe("unsure");
  log = [storedOf(7, ended())];
  live.changes.events++; // connected again
  upload.look();
  await vi.advanceTimersByTimeAsync(0);
  expect(upload.step).toBeNull();
});

test("an old upload in the log is not this one", async () => {
  log = [storedOf(7, ended({ ts: START / 1000 - 60 }))];
  void upload.send(file);
  await answer(html(524));
  await vi.advanceTimersByTimeAsync(0);
  expect(upload.step).toBe("unsure");
});

test("the clock of the device can be wrong", async () => {
  live.ahead = -3_600_000;
  void upload.send(file);
  await answer(html(524));
  live.events = [ended({ ts: START / 1000 - 3595 })];
  upload.look();
  expect(upload.step).toBeNull();
});

test("it does not wait forever", async () => {
  void upload.send(file);
  await answer(html(524));
  await vi.advanceTimersByTimeAsync(299_000);
  expect(upload.step).toBe("unsure");
  await vi.advanceTimersByTimeAsync(2_000);
  expect(upload.step).toBeNull();
  expect(upload.result!.text).toMatch(/^Sonuç öğrenilemedi/);
});

test("an expired session ends it", async () => {
  void upload.send(file);
  await answer(redirect());
  expect(upload.step).toBeNull();
  expect(upload.result!.isRefused).toBe(true);
});

test("whoever went to another page is told there", async () => {
  void upload.send(file);
  go(hrefOf("play"));
  upload.forget(); // the page says that it goes
  expect(upload.step).toBe("sending");
  await answer(json({ text: "Çalışıyor" }));
  expect(toasts.shown.map(({ text, isError }) => [text, isError])).toEqual([["Çalışıyor", false]]);
  expect(upload.result!.text).toBe("Çalışıyor");
  upload.forget();
  expect(upload.result).toBeNull();
});

test("only what is obvious is refused here", () => {
  const big = { size: 2048 } as File;
  expect(objectionTo([file], 1024)).toBeNull();
  expect(objectionTo([big], 2048)).toBeNull();
  expect(objectionTo([big], null)).toBeNull();
  expect(objectionTo([big], 1024)).toBe("Dosya çok büyük, en fazla 1 KB olabilir.");
  expect(objectionTo([file, file], 1024)).toMatch(/^Yalnızca bir dosya/);
});

const healthOf = (state: Cookies["state"], problem: string | null = null): Health => ({
  problem,
  since: problem === null ? null : START / 1000 - 3600,
  text: null,
  cookies: { present: state !== "missing", changed_at: null, state },
});

test("what is known of the cookies", () => {
  const texts = (health: Health | null) => stateOf(health, START).text;
  expect(texts(healthOf("usable"))).toBe("Çalışıyor.");
  expect(texts(healthOf("missing"))).toMatch(/^Dosya yok/);
  expect(texts(healthOf("untested"))).toMatch(/henüz denenmedi/);
  expect(texts(healthOf("no login"))).toMatch(/oturumu yok/);
  expect(texts(healthOf("usable", "cookies"))).toBe(
    "Çalışmıyor: YouTube bu çerezleri geçersiz sayıyor. Başlangıcı: bugün 14:00.",
  );
  expect(texts(healthOf("missing", "bot_check"))).toMatch(/^Dosya yok.*bot doğrulaması.*14:00\.$/);
  expect(texts(healthOf("untested", "blocked"))).toMatch(/henüz denenmedi.*engelliyor/);
  expect(texts(healthOf("usable", "blocked"))).not.toMatch(/alışıyor/);
  expect(texts(healthOf("usable", "a new one"))).toMatch(/sorun/);
  expect(texts(null)).not.toBe("");
  expect(texts(healthOf(null))).not.toBe("");
  expect(stateOf(healthOf("usable"), START).isBad).toBe(false);
  expect(stateOf(healthOf("usable", "cookies"), START).isBad).toBe(true);
});
