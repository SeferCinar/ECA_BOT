import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Added } from "./added";
import { asks } from "./asks.svelte";
import { live } from "./live.svelte";
import { openMarks } from "./marks.svelte";
import { addLink, addSong, playFavorites, playList, saveSong, songEntries } from "./songs";
import { itemOf, json } from "./testing";
import { dismiss, toasts } from "./toasts.svelte";

const { track } = itemOf("a");
const ADDED: Added = { count: 1, title: "Yol", position: 2, connected: true, paused: false };

let answer: () => Response;
const fetch = vi.fn(async (_address: string, _options: RequestInit) => answer());
const sent = () =>
  fetch.mock.calls.map(([address, { body }]) => [address, JSON.parse(body as string)]);

beforeEach(() => {
  fetch.mockClear();
  vi.stubGlobal("fetch", fetch);
  live.guild = "1";
  asks.clear();
  for (const toast of toasts.shown) dismiss(toast.id);
});
afterEach(() => void vi.unstubAllGlobals());

test("a song goes by its key, a link as it is", async () => {
  answer = () => json(ADDED);
  expect(await addSong(track)).toBe(true);
  expect(await addLink("https://youtu.be/x")).toBe(true);
  expect(sent()).toEqual([
    ["/api/guilds/1/queue", { key: "yt:a" }],
    ["/api/guilds/1/play", { text: "https://youtu.be/x" }],
  ]);
  expect(asks.voice).toBeNull();
  expect(toasts.shown).toHaveLength(1); // the same text once
});

test("without a voice channel it is asked for one", async () => {
  answer = () => json({ ...ADDED, connected: false });
  await addSong(track);
  expect(asks.voice).toEqual({ why: "" });

  answer = () => json({ ...ADDED, connected: false, voice_error: "Bağlanma iznim yok" });
  await addSong(track);
  expect(asks.voice).toEqual({ why: "Bağlanma iznim yok" });
  expect(toasts.shown[0]!.isError).toBe(false); // the song is in the queue all the same
});

test("not if another server is shown by now", async () => {
  answer = () => {
    live.guild = "2";
    return json({ ...ADDED, connected: false });
  };
  await addSong(track);
  expect(asks.voice).toBeNull();
});

test("a refusal is told", async () => {
  answer = () => json({ error: "Olmadı" }, 400);
  expect(await addSong(track)).toBe(false);
  expect(toasts.shown[0]).toMatchObject({ text: "Olmadı", isError: true });
});

test("only songs of the queue can be saved", async () => {
  const labels = (entries: { label: string }[]) => entries.map((entry) => entry.label);
  expect(labels(songEntries(track))).toEqual([
    "Kuyruğa ekle",
    "Listeye ekle",
    "Favorilere ekle",
    "Autoplay'de çalma",
  ]);
  expect(labels(songEntries(track, itemOf("a")))).toContain("MP3 kaydet");
  answer = () => json({});
  await saveSong(itemOf("a"));
  expect(sent()).toEqual([["/api/guilds/1/save", { item_id: "a" }]]);
});

test("the menu tells what can be changed about a song", async () => {
  answer = () => json({ songs: [track] });
  openMarks();
  await new Promise((resolve) => setTimeout(resolve));
  const labels = songEntries(track).map((entry) => entry.label);
  expect(labels.slice(2)).toEqual(["Favorilerden çıkar", "Autoplay'de yine çalsın"]);
});

test("the shared favorites are queued", async () => {
  answer = () => json({ ...ADDED, title: "Ortak favoriler", count: 3, missing: 0 });
  await playFavorites();
  expect(sent()).toEqual([["/api/guilds/1/favorites/play", {}]]);
  expect(toasts.shown[0]!.text).toMatch(/Ortak favoriler.+ listesinden 3 şarkı/);
});

test("a whole list is queued by its name", async () => {
  answer = () => json({ ...ADDED, count: 3, connected: false, missing: 1, cut: false });
  await playList("a/b%2F?#");
  expect(sent()).toEqual([["/api/guilds/1/playlists/play", { name: "a/b%2F?#" }]]);
  expect(toasts.shown[0]!.text).toMatch(/1 şarkının dosyası/);
  expect(asks.voice).toEqual({ why: "" });
});
