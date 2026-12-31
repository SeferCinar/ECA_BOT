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
let sent: string[]; // the ids

const OTHER = "f".repeat(32);

// Events about the last upload, unless `data` has another id.
const received = (data: LiveEvent["data"] = {}) =>
  eventOf({ kind: "cookies_received", level: "debug", data: { upload: sent.at(-1), ...data } });
const ended = (data: LiveEvent["data"] = {}) =>
  eventOf({ kind: "command", data: { action: "cookies", upload: sent.at(-1), ...data } });
function hear(...events: LiveEvent[]) {
  live.events = [...live.events, ...events];
  upload.look(); // as the $effect of the App
}

beforeEach(() => {
  vi.useFakeTimers({ now: START });
  stubHistory();
  go(hrefOf("settings"));
  upload = new Upload();
  sent = [];
  live.status = "open";
  log = [];
  live.guild = "1";
  live.events = [];
  vi.stubGlobal("fetch", (address: string, { headers }: RequestInit) => {
    if (address.includes("/events?")) {
      return log ? Promise.resolve(json({ events: log })) : Promise.reject(new TypeError("cut"));
    }
    sent.push(new Headers(headers).get("X-Upload-Id") ?? "");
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
  expect(sent.length).toBe(1);
  await answer(html(524));
  void upload.send(file);
  expect(sent.length).toBe(1);
});

test("each upload has an id of its own, which says nothing about the file", async () => {
  void upload.send(file);
  await answer(json({ text: "ok" }));
  void upload.send(file);
  expect(sent[0]).toMatch(/^[0-9a-f]{32}$/);
  expect(sent[1]).toMatch(/^[0-9a-f]{32}$/);
  expect(sent[1]).not.toBe(sent[0]);
});

test("after a cut the bot says that it has the file, and how it ended", async () => {
  for (const cut of [html(524), new TypeError("cut")]) {
    upload = new Upload();
    live.events = [];
    void upload.send(file);
    hear(received());
    expect(upload.step).toBe("sending");
    await answer(cut);
    expect([upload.step, upload.result]).toEqual(["trying", null]);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(upload.step).toBe("trying");
    hear(ended());
    expect(upload.step).toBeNull();
    expect(upload.result).toMatchObject({ isRefused: false });
    expect(upload.result!.text).toContain("Ayarlar → YouTube çerezi");
  }
});

test("why it was refused is told also after a cut", async () => {
  void upload.send(file);
  await answer(html(524));
  hear(ended({ error: "🍪 Eskisi kalıyor" }));
  expect(upload.result).toEqual({ text: "🍪 Eskisi kalıyor", isRefused: true });
});

test("the upload of another tab does not count", async () => {
  void upload.send(file);
  await answer(html(524));
  hear(received({ upload: OTHER }), ended({ upload: OTHER }), ended({ upload: undefined }));
  expect(upload.step).toBe("unsure");
  hear(received());
  hear(ended({ upload: OTHER }));
  expect(upload.step).toBe("trying");
});

test("a file that did not arrive can be sent again soon", async () => {
  void upload.send(file);
  await answer(new TypeError("changed on the disk"));
  await vi.advanceTimersByTimeAsync(4_000);
  expect(upload.step).toBe("unsure");
  await vi.advanceTimersByTimeAsync(2_000);
  expect(upload.step).toBeNull();
  expect(upload.result).toMatchObject({ isRefused: true });
  expect(upload.result!.text).toMatch(/bota ulaşmadı/);
  void upload.send(file);
  expect(sent.length).toBe(2);
});

test("without a connection nobody knows whether it arrived", async () => {
  live.status = "lost";
  void upload.send(file);
  await answer(html(502));
  await vi.advanceTimersByTimeAsync(60_000);
  expect(upload.step).toBe("unsure");
  live.status = "open";
  upload.look();
  await vi.advanceTimersByTimeAsync(6_000);
  expect(upload.step).toBeNull();
  expect(upload.result!.text).toMatch(/bota ulaşmadı/);
});

test("what happened while the panel heard nothing is in the log", async () => {
  live.status = "lost";
  log = null;
  void upload.send(file);
  await answer(new TypeError("cut"));
  const [id] = sent;
  log = [storedOf(6, received({ upload: id }))];
  live.status = "open";
  live.changes.events++;
  upload.look();
  await vi.advanceTimersByTimeAsync(0);
  expect(upload.step).toBe("trying");
  log = [storedOf(7, ended({ upload: id })), ...log];
  live.changes.events++; // once more
  upload.look();
  await vi.advanceTimersByTimeAsync(0);
  expect(upload.step).toBeNull();
});

test("as long as the log cannot be read, it is asked again", async () => {
  log = null;
  void upload.send(file);
  await answer(html(502));
  await vi.advanceTimersByTimeAsync(12_000);
  expect(upload.step).toBe("unsure");
  log = [];
  await vi.advanceTimersByTimeAsync(6_000);
  expect(upload.result!.text).toMatch(/bota ulaşmadı/);
});

test("whoever does not want to wait can stop", async () => {
  void upload.send(file);
  upload.stop(); // the answer can still come
  expect(upload.step).toBe("sending");
  await answer(html(524));
  hear(received());
  upload.stop();
  expect([upload.step, upload.result]).toEqual([null, null]);
  void upload.send(file);
  hear(ended({ upload: sent[0] })); // the end of the first one
  await vi.advanceTimersByTimeAsync(400_000);
  expect(upload.step).toBe("sending");
});

test("it does not wait forever", async () => {
  void upload.send(file);
  await answer(html(524));
  hear(received());
  await vi.advanceTimersByTimeAsync(299_000);
  expect(upload.step).toBe("trying");
  await vi.advanceTimersByTimeAsync(2_000);
  expect(upload.step).toBeNull();
  expect(upload.result!.text).toMatch(/^Sonuç öğrenilemedi.*Ayarlar → YouTube çerezi/);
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
  expect(texts(healthOf("unproven"))).toMatch(/henüz bilinmiyor/);
  expect(texts(healthOf("no login"))).toMatch(/oturumu yok/);
  expect(texts(healthOf("usable", "cookies"))).toBe(
    "Çalışmıyor: YouTube bu çerezleri geçersiz sayıyor. Başlangıcı: bugün 14:00.",
  );
  expect(texts(healthOf("missing", "bot_check"))).toMatch(/^Dosya yok.*bot doğrulaması.*14:00\.$/);
  expect(texts(healthOf("unproven", "blocked"))).toMatch(/henüz bilinmiyor.*engelliyor/);
  expect(texts(healthOf("usable", "blocked"))).not.toMatch(/alışıyor/);
  expect(texts(healthOf("usable", "a new one"))).toMatch(/sorun/);
  expect(texts(null)).not.toBe("");
  expect(texts(healthOf(null))).not.toBe("");
  expect(stateOf(healthOf("usable"), START).isBad).toBe(false);
  expect(stateOf(healthOf("usable", "cookies"), START).isBad).toBe(true);
});
