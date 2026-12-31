import { beforeEach, expect, test, vi } from "vitest";
import { live } from "./live.svelte";
import { blocks, favorites, marks, openMarks, setBlocked, setFavorite } from "./marks.svelte";
import { itemOf, json } from "./testing";
import { dismiss, toasts } from "./toasts.svelte";

const [a, b] = [itemOf("a").track, itemOf("b").track];
const settle = () => new Promise((resolve) => setTimeout(resolve));
let kept: Record<string, object[]>; // what the bot has, by guild and kind
let refusal: string | null;
let release: (() => void) | null; // of requests that change something

const fetch = vi.fn(async (address: string, _options: RequestInit) => {
  const [, guild, kind, action] = /guilds\/(.+?)\/(.+?)(?:\/(.+))?$/.exec(address)!;
  if (!action) return json({ songs: kept[`${guild} ${kind}`] ?? [] });
  if (release) await new Promise<void>((resolve) => (release = resolve));
  return refusal ? json({ error: refusal }, 400) : json({ title: "x" });
});
const sent = () =>
  fetch.mock.calls.flatMap(([address, { body }]) =>
    body ? [`${address.replace("/api/guilds/", "")} ${JSON.parse(body as string).key}`] : [],
  );
const asked = () => fetch.mock.calls.filter(([, { body }]) => !body).length;

beforeEach(async () => {
  vi.stubGlobal("fetch", fetch);
  kept = { "1 favorites": [a], "1 blocks": [] };
  refusal = release = null;
  live.guild = "1";
  live.changes.favorites++; // nothing is kept of the test before
  live.changes.blocks++;
  openMarks();
  await settle();
  fetch.mockClear();
  for (const toast of toasts.shown) dismiss(toast.id);
  return () => vi.unstubAllGlobals();
});

test("what the bot has is marked", () => {
  expect([marks.isFavorite(a), marks.isFavorite(b)]).toEqual([true, false]);
  expect(marks.isBlocked(a)).toBe(false);
});

test("a change is shown at once and sent once", async () => {
  const setting = setFavorite(b, true);
  expect(marks.isFavorite(b)).toBe(true);
  expect(await setting).toBe(true);
  expect(marks.isFavorite(b)).toBe(true);
  expect(favorites.shown?.map((song) => song.key)).toEqual(["yt:b", "yt:a"]);
  await setBlocked(b, true);
  expect(blocks.shown).toEqual([b]);
  await setFavorite(a, false);
  expect(favorites.shown).toEqual([b]);
  expect(sent()).toEqual(["1/favorites/add yt:b", "1/blocks/add yt:b", "1/favorites/remove yt:a"]);
});

test("a refused change is taken back and told", async () => {
  refusal = "Favoriler dolu";
  const setting = setFavorite(b, true);
  expect(marks.isFavorite(b)).toBe(true);
  expect(await setting).toBe(false);
  expect(marks.isFavorite(b)).toBe(false);
  expect(toasts.shown[0]).toMatchObject({ text: "Favoriler dolu", isError: true });
});

test("of two quick clicks the last one stays", async () => {
  release = () => {};
  const first = setFavorite(b, true);
  await settle();
  const second = setFavorite(b, false);
  expect(marks.isFavorite(b)).toBe(false);
  release();
  release = null;
  await Promise.all([first, second]);
  expect(sent()).toEqual(["1/favorites/add yt:b", "1/favorites/remove yt:b"]); // one by one
  expect(marks.isFavorite(b)).toBe(false);
});

test("three quick clicks need no more than the first one asked for", async () => {
  release = () => {};
  const all = [setFavorite(b, true)];
  await settle();
  all.push(setFavorite(b, false), setFavorite(b, true));
  release();
  release = null;
  await Promise.all(all);
  expect(sent()).toEqual(["1/favorites/add yt:b"]);
  expect(marks.isFavorite(b)).toBe(true);
});

test("they are asked for again when something changed or the connection was lost", async () => {
  openMarks();
  expect(asked()).toBe(0);
  kept["1 favorites"] = [b];
  live.changes.favorites++;
  openMarks();
  await settle();
  expect(asked()).toBe(1);
  expect([marks.isFavorite(a), marks.isFavorite(b)]).toEqual([false, true]);
});

test("the marks of another server are not shown", async () => {
  live.guild = "2";
  expect(marks.isFavorite(a)).toBe(false); // also before its own are there
  expect(favorites.shown).toBeNull();
  openMarks();
  await settle();
  expect(marks.isFavorite(a)).toBe(false);
  expect(favorites.shown).toEqual([]);
});

test("a change that arrives after the server was left does not show in the other one", async () => {
  release = () => {};
  const setting = setFavorite(b, true);
  await settle();
  live.guild = "2";
  openMarks();
  await settle();
  expect(marks.isFavorite(b)).toBe(false);
  release();
  await setting;
  expect(sent()).toEqual(["1/favorites/add yt:b"]);
  expect(marks.isFavorite(b)).toBe(false);
});

test("without a server nothing is asked", () => {
  live.guild = "0";
  openMarks();
  expect(asked()).toBe(0);
});
