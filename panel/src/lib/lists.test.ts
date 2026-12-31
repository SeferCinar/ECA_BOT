import { beforeEach, expect, test, vi } from "vitest";
import { createList, keepList } from "./answers";
import { asks } from "./asks.svelte";
import * as lists from "./lists.svelte";
import { live } from "./live.svelte";
import { go, hrefOf, route } from "./route.svelte";
import { itemOf, json, stubHistory } from "./testing";
import type { LiveEvent } from "./types";

const NAME = 'a/b%2F?#"<b>🎵';
const songs = ["a", "b", "c"].map((id) => itemOf(id).track);
let kind: string;
let all: object[]; // what the page of all lists has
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
  if (lists.songs.failure !== null || lists.opened.isGone) lists.openLists();
  lists.endQuestions();
}

/** The songs of which lists were asked for. */
const opened = () => asked().filter((address) => address.includes("/songs?")).map(nameIn);

/** Something changed, as the live state tells it. */
function change(...news: LiveEvent[]) {
  live.events = [...live.events, ...news];
  look();
  live.changes.playlists++;
  look();
}

async function open(name: string) {
  go(hrefOf("playlist", { name }));
  look();
  await settle();
  look();
}

beforeEach(async () => {
  stubHistory();
  fetch.mockClear();
  vi.stubGlobal("fetch", fetch);
  kind = "saved";
  all = [];
  answer = (address) =>
    address.endsWith("/playlists")
      ? json({ playlists: all })
      : json({ name: nameIn(address), kind, link: null, count: 3, cut: false, songs });
  live.guild = "1";
  live.changes.playlists++; // nothing is kept of the test before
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

test("a linked list that is still awaited is not asked for again", async () => {
  const saved = answer;
  let release = (_: Response) => {};
  const pending = new Promise<Response>((resolve) => (release = resolve));
  fetch.mockImplementationOnce(() => pending);
  await open("Yeni");
  change(event("create", "x"));
  change(event("create", "y"));
  live.changes.playlists++; // connected again
  look();
  change(event("rename", "Yeni 2", { old_name: "Yeni" }));
  expect(opened()).toEqual([NAME, "Yeni"]);
  kind = "linked";
  release(saved("http://x/?name=Yeni"));
  await settle();
  look();
  await settle();
  expect(opened()).toEqual([NAME, "Yeni"]);
  expect(lists.songs.answer?.name).toBe("Yeni 2"); // the answer still has the old one
});

test("a saved list that changed while it was awaited is asked for once more", async () => {
  let release = (_: Response) => {};
  fetch.mockImplementationOnce(() => new Promise((resolve) => (release = resolve)));
  await open("Yaz");
  change(event("add", "Yaz"));
  change(event("add", "Yaz"));
  expect(opened()).toEqual([NAME, "Yaz"]);
  release(answer("http://x/?name=Yaz"));
  await settle();
  look();
  look();
  expect(opened()).toEqual([NAME, "Yaz", "Yaz"]);
});

test("a linked list that failed is asked for by the button or by opening it only", async () => {
  const good = answer;
  all = [{ name: "Yeni", kind: "linked", link: "https://x", count: null }];
  answer = (address) =>
    address.includes("/songs?") ? json({ error: "Olmadı" }, 400) : json({ playlists: all });
  await open("Yeni");
  await settle();
  look();
  for (const other of ["x", "y", "z"]) change(event("create", other));
  change(event("rename", "Yeni 2", { old_name: "Yeni" }));
  await settle();
  look();
  expect(opened()).toEqual([NAME, "Yeni"]);
  expect(lists.songs.failure).toBe("Olmadı");
  kind = "linked";
  answer = good;
  lists.openAgain();
  await settle();
  look();
  expect(opened()).toEqual([NAME, "Yeni", "Yeni 2"]);
  expect(lists.songs.answer?.name).toBe("Yeni 2");
});

test("a saved list that failed comes back with the next change", async () => {
  const good = answer;
  all = [{ name: "Yaz", kind: "saved", link: null, count: 3 }];
  answer = (address) =>
    address.includes("/songs?") ? json({ error: "Olmadı" }, 500) : json({ playlists: all });
  await open("Yaz");
  await settle();
  look();
  expect(opened()).toEqual([NAME, "Yaz"]); // not again and again
  answer = good;
  change();
  await settle();
  expect(lists.songs.answer?.name).toBe("Yaz");
});

test("when the list is gone, so are the questions about it", () => {
  asks.rename = { name: NAME };
  asks.drop = { name: NAME, details: "" };
  look();
  expect(asks.drop).not.toBeNull();
  live.events = [event("delete", NAME)];
  look();
  expect([asks.rename, asks.drop]).toEqual([null, null]);
  expect(lists.opened.name).toBe(NAME);
});

test("a list that is only called otherwise now is not gone, also if its songs are not there", async () => {
  all = [{ name: "Yeni", kind: "linked", link: "https://x", count: null }];
  answer = (address) =>
    address.includes("/songs?") ? json({ error: "Olmadı" }, 400) : json({ playlists: all });
  await open("Yeni");
  await settle();
  look();
  const rename = (asks.rename = { name: "Yeni" });
  all = [{ name: "Yeni 2", kind: "linked", link: "https://x", count: null }];
  change(event("rename", "Yeni 2", { old_name: "Yeni" }));
  expect(asks.rename).toBe(rename);
  await settle();
  look();
  expect(asks.rename).toBe(rename);
  expect(lists.opened.name).toBe("Yeni 2");
});

test("also if nothing but a refusal tells it", async () => {
  asks.drop = { name: NAME, details: "" };
  answer = (address) =>
    address.includes("/songs?") ? json({ error: "Yok" }, 400) : json({ playlists: [] });
  live.changes.playlists++;
  look();
  await settle();
  look();
  expect(asks.drop).toBeNull();
});

/** The open list is deleted. */
async function removed() {
  all = [];
  change(event("delete", NAME));
  await settle();
  look();
}

/** Somebody links a list under the same name. */
async function linkedAgain() {
  kind = "linked";
  all = [{ name: NAME, kind, link: "https://x", count: null }];
  change(event("link", NAME));
  await settle();
  look();
}

/** There is a connection again. */
function connect() {
  for (const what of ["playlists", "settings", "library", "events"] as const) live.changes[what]++;
  look();
}

test("a list that is made again under the name of the deleted one is shown", async () => {
  const good = answer;
  await removed();
  expect(lists.opened.isGone).toBe(true);
  answer = good;
  await linkedAgain();
  expect(lists.opened.isGone).toBe(false);
  await settle();
  expect(lists.songs.answer?.kind).toBe("linked");
  expect(opened()).toEqual([NAME, NAME]);
});

test("YouTube is asked for it once, however often other lists change", async () => {
  const good = answer;
  await removed();
  for (const other of ["x", "y"]) change(event("create", other));
  expect(opened()).toEqual([NAME]);
  let release = (_: Response) => {};
  answer = (address) => good(address);
  fetch.mockImplementation((address) =>
    address.includes("/songs?")
      ? new Promise((resolve) => (release = resolve))
      : Promise.resolve(good(address)),
  );
  await linkedAgain();
  expect(lists.songs.isOpen).toBe(true); // not the songs of the deleted one
  for (const other of ["x", "y"]) change(event("create", other));
  expect(opened()).toEqual([NAME, NAME]);
  release(json({ error: "YouTube yanıt vermedi" }, 400));
  await settle();
  look();
  for (const other of ["x", "y"]) {
    change(event("create", other));
    await settle();
  }
  expect(opened()).toEqual([NAME, NAME]);
  // The page can say why, and has the button.
  expect([lists.opened.isGone, lists.songs.failure]).toEqual([false, "YouTube yanıt vermedi"]);
  fetch.mockImplementation(async (address: string) => answer(address));
});

test("a list that came back while there was no connection is shown too", async () => {
  await removed();
  all = [{ name: NAME, kind: "saved", link: null, count: 3 }];
  connect();
  await settle();
  look();
  await settle();
  expect(lists.opened.isGone).toBe(false);
  expect(keys()).toBe("abc");
});

/** To the first list, as the browser does it. */
function goBack(state: unknown) {
  history.replaceState(state, "", "");
  go(hrefOf("playlist", { name: NAME }), true);
}

test("a list that was deleted and linked again while another page was open is shown", async () => {
  const back = history.state;
  go(hrefOf("playlists"));
  await settle();
  const link = { name: NAME, kind: "linked", link: "https://x", count: null };
  for (all of [[], [link]]) {
    live.events = [...live.events, event(all.length ? "link" : "delete", NAME)];
    live.changes.playlists++;
    lists.openLists(); // what that page does
    await settle();
  }
  kind = "linked";
  goBack(back);
  for (let turn = 0; turn < 3; turn++) {
    look();
    await settle();
  }
  expect(lists.opened.isGone).toBe(false);
  expect(lists.songs.answer?.kind).toBe("linked"); // not the songs of the deleted one
  expect(opened()).toEqual([NAME, NAME]);
});

test("but it is gone if all lists were asked for before it was deleted", async () => {
  const back = history.state;
  all = [{ name: NAME, kind: "saved", link: null, count: 3 }];
  lists.openLists();
  await settle();
  go(hrefOf("logs"));
  live.events = [...live.events, event("delete", NAME)];
  live.changes.playlists++;
  all = [];
  goBack(back);
  look();
  await settle();
  look();
  expect(lists.opened.isGone).toBe(true);
  expect(opened()).toEqual([NAME]);
});

test("a list that was made here is loaded once", async () => {
  const good = answer;
  answer = (address) => (address.includes("/songs?") ? good(address) : json({ name: "Yaz" }));
  await createList((asks.create = {}), "Yaz");
  look();
  await settle();
  change(event("create", "Yaz"));
  expect(opened()).toEqual([NAME, "Yaz"]);
  change(event("add", "Yaz"));
  expect(opened()).toEqual([NAME, "Yaz", "Yaz"]);
});

test("but not if there was no connection between the event and the news of it", async () => {
  const good = answer;
  answer = (address) => (address.includes("/songs?") ? good(address) : json({ name: "Yaz" }));
  await createList((asks.create = {}), "Yaz");
  look();
  await settle();
  live.events = [...live.events, event("create", "Yaz")];
  look();
  connect(); // what somebody else did meanwhile, nothing tells
  await settle();
  expect(opened()).toEqual([NAME, "Yaz", "Yaz"]);
});

test("nor if its first load failed", async () => {
  const good = answer;
  let isDown = true;
  answer = (address) => {
    if (address.includes("/songs?")) return isDown ? json({ error: "Olmadı" }, 500) : good(address);
    return address.endsWith("/playlists") ? json({ playlists: all }) : json({ name: "Yaz" });
  };
  for (const isLate of [false, true]) {
    [isDown, all] = [true, []];
    await createList((asks.create = {}), "Yaz");
    look();
    if (!isLate) await settle();
    all = [{ name: "Yaz", kind: "saved", link: null, count: 0 }];
    change(event("create", "Yaz"));
    isDown = isLate; // else it fails only after the news
    await settle();
    isDown = false;
    for (let turn = 0; turn < 3; turn++) {
      look();
      await settle();
    }
    expect([lists.songs.failure, keys()]).toEqual([null, "abc"]);
    go(hrefOf("playlist", { name: NAME }));
    look();
    await settle();
  }
});

test("so is a copy, but not if something else changed too", async () => {
  const good = answer;
  const done = { name: "Kopya", count: 1, repeated: 0, cut: false };
  answer = (address) => (address.includes("/songs?") ? good(address) : json(done));
  for (const news of [[], [event("add", "Kopya")]]) {
    const list = { title: "", link: "https://x" };
    const copying = keepList((asks.name = { list, way: "copy" }), "Kopya");
    live.events = [...live.events, event("import", "Kopya")]; // before the answer
    await copying;
    look();
    await settle();
    change(...news);
    await settle();
  }
  expect(opened()).toEqual([NAME, "Kopya", "Kopya", "Kopya"]);
});
