import { beforeEach, expect, test, vi } from "vitest";
import { asks } from "./asks.svelte";
import { live } from "./live.svelte";
import { go, hrefOf } from "./route.svelte";
import { itemOf, stubHistory } from "./testing";

const list = { ref: "PL1", title: "Yol", link: "https://x", cut: false, songs: [] };

beforeEach(() => {
  stubHistory();
  live.guild = "1";
  asks.clear();
  return () => vi.unstubAllGlobals();
});

/** Every question is open, then `change` happens. */
function openAfter(change: () => void) {
  asks.arrive();
  asks.list = { track: itemOf("a").track };
  asks.name = { list, way: "link" };
  asks.voice = { why: "" };
  asks.create = {};
  asks.source = {};
  asks.rename = { name: "Yol" };
  asks.drop = { name: "Yol", details: "" };
  asks.steps = { op: "a" };
  change();
  asks.arrive();
  const kinds = ["list", "name", "voice", "create", "source", "rename", "drop", "steps"] as const;
  return kinds.filter((kind) => asks[kind] !== null);
}

test("another page or list ends the questions about it, the voice channel is not", () => {
  expect(openAfter(() => go(hrefOf("collection", { ref: "PL2" })))).toEqual(["voice"]);
});

test("another server ends all questions", () => {
  expect(openAfter(() => (live.guild = "2"))).toEqual([]);
});

test("another server ends them also together with another page", () => {
  const change = () => {
    go(hrefOf("play"));
    live.guild = "2";
  };
  expect(openAfter(change)).toEqual([]);
});

test("nothing else does", () => {
  expect(openAfter(() => live.changes.playlists++)).toHaveLength(8);
});

test("only the question that was answered ends", () => {
  const track = itemOf("a").track;
  const old = { track };
  asks.list = old;
  asks.list = null;
  const again = (asks.list = { track }); // the same song, asked anew
  asks.end(old);
  expect(asks.list).toBe(again);
  asks.end(again);
  expect(asks.list).toBeNull();
});
