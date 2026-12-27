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
  change();
  asks.arrive();
  const { list: song, name, voice, create, source, rename, drop } = asks;
  return [song, name, voice, create, source, rename, drop].filter(Boolean).length;
}

test("another page or list ends all questions", () => {
  expect(openAfter(() => go(hrefOf("collection", { ref: "PL2" })))).toBe(0);
});

test("another server ends all questions", () => {
  expect(openAfter(() => (live.guild = "2"))).toBe(0);
});

test("nothing else does", () => {
  expect(openAfter(() => live.changes.playlists++)).toBe(7);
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
