import { beforeEach, expect, test, vi } from "vitest";
import { heard, openHistory, pageIn } from "./history.svelte";
import { live } from "./live.svelte";
import { go, hrefOf } from "./route.svelte";
import { json, stubHistory } from "./testing";

const fetch = vi.fn(async (_address: string) => json({ page: 1, pages: 3, songs: [] }));
const settle = () => new Promise((resolve) => setTimeout(resolve));
const asked = () => fetch.mock.calls.map(([address]) => address.split("?")[1]);
const event = (kind: string, ts: number) => ({
  ts,
  level: "info",
  kind,
  op: null,
  message: "",
  data: {},
});

beforeEach(() => {
  stubHistory();
  fetch.mockClear();
  vi.stubGlobal("fetch", fetch);
  live.guild = "1";
  live.events = [];
  go(hrefOf("history"));
  return () => vi.unstubAllGlobals();
});

test("the first page is loaded again when a song ended", async () => {
  openHistory("ü&", 1);
  await settle();
  live.events = [event("play_ended", 1), event("command", 2)];
  openHistory("ü&", 1);
  expect(heard.answer).not.toBeNull(); // it stays until the new one is there
  live.events = [...live.events, event("command", 3)];
  openHistory("ü&", 1);
  live.changes.events++; // some were missed
  openHistory("ü&", 1);
  expect(asked()).toEqual(Array(3).fill("q=%C3%BC%26&page=1"));
});

test("a later page stays as it is", async () => {
  openHistory("", 2);
  await settle();
  live.events = [event("play_ended", 5)];
  live.changes.events++;
  openHistory("", 2);
  expect(asked()).toEqual(["q=&page=2"]);
});

test("the page in the address", () => {
  const page = (query: string) => pageIn(new URLSearchParams(query));
  expect([page(""), page("page=3"), page("page=0"), page("page=x"), page("page=1e9")]).toEqual([
    1, 3, 1, 1, 1,
  ]);
});
