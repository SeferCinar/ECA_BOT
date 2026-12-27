import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as explore from "./explore";
import { live } from "./live.svelte";
import { json } from "./testing";

const CARD = { kind: "album", ref: "MPRE", title: "Yol", subtitle: "", thumbnail: "", track: null };
const ANSWER = { cards: [], names: [], sections: [{ title: "", cards: [CARD] }] };
const fetch = vi.fn(async (_address: string) => json(ANSWER));
const settle = () => new Promise((resolve) => setTimeout(resolve));
const asked = () => fetch.mock.calls.map(([address]) => address);

beforeEach(() => {
  fetch.mockClear();
  vi.stubGlobal("fetch", fetch);
  live.guild = "1";
});
afterEach(() => void vi.unstubAllGlobals());

test("the home page is asked for once", async () => {
  explore.openHome();
  await settle();
  explore.openHome();
  expect(asked()).toEqual(["/api/guilds/1/explore/home"]);
});

test("a search keeps its signs, and each kind is a search of its own", async () => {
  explore.search("50% & ü#", "songs");
  explore.search("50% & ü#", "albums");
  await settle();
  const queries = asked().map((address) => new URL(address, "http://x").searchParams);
  expect(queries.map((query) => query.get("q"))).toEqual(["50% & ü#", "50% & ü#"]);
  expect(queries.map((query) => query.get("kind"))).toEqual(["songs", "albums"]);
});

test("files are looked for again when there can be others", async () => {
  explore.searchFiles("yol");
  await settle();
  explore.searchFiles("yol");
  expect(asked()).toHaveLength(1);
  live.changes.library++;
  explore.searchFiles("yol");
  expect(asked()).toHaveLength(2);
});

test("at most five files, by their names without the ending", () => {
  const songs = explore.songsOf(["a.b.mp3", "c", ".mp3", "d.flac", "e.mp3", "f.mp3"]);
  expect(songs.map((song) => song.title)).toEqual(["a.b", "c", ".mp3", "d", "e"]);
  expect(songs[0]!.key).toBe("file:a.b.mp3");
  expect(explore.songsOf(Array(9).fill("x"), 7)).toHaveLength(7);
});

test("an unknown kind in the address means songs", () => {
  expect(explore.kindIn(new URLSearchParams("kind=albums"))).toBe("albums");
  expect(explore.kindIn(new URLSearchParams("kind=toString"))).toBe("songs");
  expect(explore.kindIn(new URLSearchParams())).toBe("songs");
});

test("a home page with nothing on it is a failure, and asked for again", async () => {
  explore.home.ask("other", async () => ({ sections: [] })); // forget the kept one
  await settle();
  fetch.mockImplementation(async () => json({ sections: [{ title: "Boş", cards: [] }] }));
  explore.openHome();
  await settle();
  expect(explore.home.answer).toBeNull();
  expect(explore.home.failure).toMatch(/boş/);
  explore.openHome();
  expect(asked()).toHaveLength(2);
});
