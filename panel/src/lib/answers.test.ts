import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
  addToList,
  createList,
  deleteList,
  joinChannel,
  keepList,
  keepSource,
  renameList,
} from "./answers";
import { asks } from "./asks.svelte";
import { live } from "./live.svelte";
import { go, hrefOf, route } from "./route.svelte";
import { itemOf, json, stubHistory } from "./testing";
import { dismiss, toasts } from "./toasts.svelte";

const [first, second] = [itemOf("a").track, itemOf("b").track];
const list = { ref: "PL1", title: "Yol", link: "https://x/PL1", cut: false, songs: [] };

let release: (response: Response) => void;
const fetch = vi.fn(
  (_address: string, _options: RequestInit) =>
    new Promise<Response>((resolve) => (release = resolve)),
);
const sent = () =>
  fetch.mock.calls.map(([address, { body }]) => [address, JSON.parse(body as string)]);

beforeEach(() => {
  stubHistory();
  go(hrefOf("playlist", { name: "Yol" }));
  fetch.mockClear();
  vi.stubGlobal("fetch", fetch);
  live.guild = "1";
  asks.clear();
  for (const toast of toasts.shown) dismiss(toast.id);
});
afterEach(() => void vi.unstubAllGlobals());

test("a song goes into a new list with one request", async () => {
  const ask = (asks.list = { track: first });
  const adding = addToList(ask, "Yaz", true);
  release(json({ name: "Yaz", title: "Şarkı a" }));
  await adding;
  expect(sent()).toEqual([
    ["/api/guilds/1/playlists/add", { name: "Yaz", key: "yt:a", create: true }],
  ]);
  expect(asks.list).toBeNull();
});

test("a list that is there is not made", async () => {
  const adding = addToList((asks.list = { track: first }), "Yaz", false);
  release(json({ name: "Yaz", title: "Şarkı a" }));
  await adding;
  expect(sent()[0]![1]).toMatchObject({ create: false });
});

test("a question that was asked meanwhile stays, and the song is the one of the first", async () => {
  const adding = addToList((asks.list = { track: first }), "Yaz", true);
  asks.list = null; // Escape
  const other = (asks.list = { track: second });
  live.guild = "2";
  release(json({ name: "Yaz", title: "Şarkı a" }));
  await adding;
  expect(sent()).toEqual([
    ["/api/guilds/1/playlists/add", expect.objectContaining({ key: "yt:a" })],
  ]);
  expect(asks.list).toBe(other);
});

test("after a refusal the question stays", async () => {
  const ask = (asks.list = { track: first });
  const adding = addToList(ask, "Yaz", true);
  release(json({ error: "Olmadı" }, 400));
  await adding;
  expect(asks.list).toBe(ask);
  expect(toasts.shown[0]).toMatchObject({ text: "Olmadı", isError: true });
});

test("a list is kept as the one that was asked about", async () => {
  const keeping = keepList((asks.name = { list, way: "import" }), "Kopya");
  const other = (asks.name = { list: { ...list, link: "https://x/PL2" }, way: "link" });
  release(json({ name: "Kopya", count: 1, repeated: 0, cut: false }));
  await keeping;
  expect(sent()).toEqual([
    ["/api/guilds/1/playlists/import", { name: "Kopya", url: "https://x/PL1" }],
  ]);
  expect(asks.name).toBe(other);
});

test("a channel that is joined ends only its own question", async () => {
  const channel = { id: "9", name: "Genel", people: 1, here: false };
  const joining = joinChannel((asks.voice = { why: "" }), channel);
  const other = (asks.voice = { why: "Bağlanma iznim yok" });
  release(json({}));
  await joining;
  expect(sent()).toEqual([["/api/guilds/1/voice/join", { channel_id: "9" }]]);
  expect(asks.voice).toBe(other);
});

const open = () => `${route.page} ${route.query.get("name")}`;

test("a new list is opened, but not if its question was left meanwhile", async () => {
  let creating = createList((asks.create = {}), "Yaz");
  asks.create = null; // Escape
  release(json({ name: "Yaz" }));
  await creating;
  expect(open()).toBe("playlist Yol");
  creating = createList((asks.create = {}), "Kış");
  release(json({ name: "Kış" }));
  await creating;
  expect(open()).toBe("playlist Kış");
  expect(asks.create).toBeNull();
  expect(sent()[1]).toEqual(["/api/guilds/1/playlists/create", { name: "Kış" }]);
});

test("a list of YouTube is linked or copied", async () => {
  let keeping = keepSource((asks.source = {}), "link", "https://x/PL1", "Yaz");
  release(json({ name: "Yaz" }));
  await keeping;
  keeping = keepSource((asks.source = {}), "import", "https://x/PL1", "Yaz");
  release(json({ name: "Yaz", count: 1, repeated: 0, cut: false }));
  await keeping;
  expect(sent()).toEqual([
    ["/api/guilds/1/playlists/link", { name: "Yaz", url: "https://x/PL1" }],
    ["/api/guilds/1/playlists/import", { name: "Yaz", url: "https://x/PL1" }],
  ]);
  expect(asks.source).toBeNull();
});

test("a copy is opened", async () => {
  const keeping = keepList((asks.name = { list, way: "copy" }), "Yol kopyası");
  release(json({ name: "Yol kopyası", count: 1, repeated: 0, cut: false }));
  await keeping;
  expect(sent()[0]![0]).toBe("/api/guilds/1/playlists/import");
  expect(open()).toBe("playlist Yol kopyası");
});

test("the page goes along with the new name, unless it was left", async () => {
  let renaming = renameList((asks.rename = { name: "Yol" }), "Yaz");
  release(json({ name: "Yaz" }));
  await renaming;
  expect(open()).toBe("playlist Yaz");
  expect(asks.rename).toBeNull();
  renaming = renameList((asks.rename = { name: "Yaz" }), "Kış");
  go(hrefOf("playlist", { name: "Başka" }));
  release(json({ name: "Kış" }));
  await renaming;
  expect(open()).toBe("playlist Başka");
  expect(sent()[0]).toEqual([
    "/api/guilds/1/playlists/rename",
    { name: "Yol", new_name: "Yaz" },
  ]);
});

test("the page of a deleted list is left, unless that has happened already", async () => {
  let deleting = deleteList((asks.drop = { name: "Yol", details: "" }));
  release(json({ name: "Yol" }));
  await deleting;
  expect(open()).toBe("playlists null");
  go(hrefOf("playlist", { name: "Yaz" }));
  deleting = deleteList((asks.drop = { name: "Yaz", details: "" }));
  asks.drop = null;
  go(hrefOf("play"));
  release(json({ name: "Yaz" }));
  await deleting;
  expect(open()).toBe("play null");
});
