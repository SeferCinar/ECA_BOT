import { beforeEach, expect, test, vi } from "vitest";
import * as lists from "./lists.svelte";
import { live } from "./live.svelte";
import { go, hrefOf, route } from "./route.svelte";
import { itemOf, json, stubHistory } from "./testing";
import type { LiveEvent } from "./types";

const NAME = 'a/b%2F?#"<b>🎵';
const songs = ["a", "b", "c"].map((id) => itemOf(id).track);
let kind: string;
let answer: (address: string) => Response;
const fetch = vi.fn(async (address: string, _options: RequestInit) => answer(address));
const settle = () => new Promise((resolve) => setTimeout(resolve));
const asked = () => fetch.mock.calls.map(([address]) => address);
const nameIn = (address: string) => new URL(address, "http://x").searchParams.get("name");
const keys = () => lists.songs.answer?.songs.map((song) => song.key.slice(3)).join("");

function event(change: string, playlist: string, more: object = {}): LiveEvent {
  const data = { change, playlist, ...more };
  return { ts: 1, level: "info", kind: "playlist_changed", op: null, message: "", data };
}

/** What the page does in its effects. */
function look() {
  lists.watchList();
  lists.openList(route.query.get("name") ?? "");
}

beforeEach(async () => {
  stubHistory();
  fetch.mockClear();
  vi.stubGlobal("fetch", fetch);
  kind = "saved";
  answer = (address) =>
    json({ name: nameIn(address), kind, link: null, count: 3, cut: false, songs });
  live.guild = "1";
  live.events = [];
  go(hrefOf("playlist", { name: NAME }));
  look();
  await settle();
  return () => vi.unstubAllGlobals();
});

test("any name arrives as it is", () => {
  expect(asked().map(nameIn)).toEqual([NAME]);
  expect(lists.songs.answer?.name).toBe(NAME);
});

test("a change loads a saved list again", async () => {
  live.changes.playlists++;
  look();
  expect(keys()).toBe("abc"); // not gone meanwhile
  await settle();
  expect(asked()).toHaveLength(2);
});

test("a linked list is not asked of YouTube again because another list changed", async () => {
  kind = "linked";
  go(hrefOf("playlist", { name: "Yeni" }));
  look();
  await settle();
  live.changes.playlists++;
  look();
  expect(asked()).toHaveLength(2); // one for each list
  go(hrefOf("playlist", { name: "Yeni" })); // opened anew
  look();
  expect(asked()).toHaveLength(3);
});

test("the page follows a new name without another step or question", async () => {
  const { entry, visit } = route;
  live.events = [event("rename", "Yeni ad", { old_name: NAME })];
  look();
  look();
  expect(route.query.get("name")).toBe("Yeni ad");
  expect([route.entry, route.visit]).toEqual([entry, visit]);
  expect(lists.songs.answer?.name).toBe("Yeni ad");
  expect(asked()).toHaveLength(1);
  live.changes.playlists++;
  look();
  expect(nameIn(asked()[1]!)).toBe("Yeni ad");
});

test("what happened to other lists, or before the page was opened, does not count", () => {
  live.events = [event("rename", "x", { old_name: "y" }), event("delete", "z")];
  look();
  expect(route.query.get("name")).toBe(NAME);
  expect(lists.opened.isGone).toBe(false);
  go(hrefOf("playlist", { name: "z" }));
  look();
  expect(lists.opened.isGone).toBe(false);
});

test("a deleted list is known as such, until another one is opened", () => {
  live.events = [event("delete", NAME)];
  look();
  expect(lists.opened.isGone).toBe(true);
  go(hrefOf("playlist", { name: "Yol" }));
  look();
  expect(lists.opened.isGone).toBe(false);
});

test("a song that was moved or taken out is so at once, with one request", async () => {
  answer = () => json({ name: NAME, title: "Şarkı b" });
  expect(await lists.moveSong(NAME, { id: "yt:c", before: "yt:a" })).toBe(true);
  expect(keys()).toBe("cab");
  expect(await lists.removeSong(NAME, songs[1]!)).toBe(true);
  expect(keys()).toBe("ca");
  const sent = fetch.mock.calls.slice(1).map(([address, { body }]) => [address, body as string]);
  expect(sent.map(([address, body]) => [address, JSON.parse(body!)])).toEqual([
    ["/api/guilds/1/playlists/move", { name: NAME, key: "yt:c", before: "yt:a" }],
    ["/api/guilds/1/playlists/remove", { name: NAME, key: "yt:b" }],
  ]);
});

test("a change of a list that was left does not reach the one that is open", async () => {
  const moving = lists.moveSong(NAME, { id: "yt:c", before: "yt:a" });
  go(hrefOf("playlist", { name: "Yol" }));
  look();
  await moving;
  await settle();
  expect(keys()).toBe("abc");
});

test("a refused move changes nothing", async () => {
  answer = () => json({ error: "Olmadı" }, 400);
  expect(await lists.moveSong(NAME, { id: "yt:c", before: null })).toBe(false);
  expect(keys()).toBe("abc");
});

test("the name proposed for a copy is another one and not too long", () => {
  expect(lists.copyNameOf("Yol")).toBe("Yol kopyası");
  const long = lists.copyNameOf("🎵".repeat(60));
  expect([...long]).toHaveLength(60);
  expect(long.endsWith("🎵 kopyası")).toBe(true);
});
