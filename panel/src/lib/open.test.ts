import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { collection, nameOf, openCollection } from "./explore";
import { titleOf } from "./format";
import * as lists from "./lists.svelte";
import { live } from "./live.svelte";
import { nameNow } from "./open";
import { go, hrefOf } from "./route.svelte";
import { json, stubHistory } from "./testing";

const settle = () => new Promise((resolve) => setTimeout(resolve));
let answer: object;

beforeEach(() => {
  stubHistory();
  vi.stubGlobal("fetch", async () => json(answer));
  live.guild = "1";
});
afterEach(() => void vi.unstubAllGlobals());

test("a page has its name in the menu", () => {
  go(hrefOf("logs"));
  expect(nameNow()).toBe("Loglar");
  go(hrefOf("playlists"));
  expect(nameNow()).toBe("Listeler");
  go(hrefOf("favorites"));
  expect(nameNow()).toBe("Ortak favoriler");
});

test("an open list has its own name, from the start and after it was renamed", async () => {
  answer = { name: "Yol", kind: "saved", songs: [] };
  go(hrefOf("playlist", { name: "Yol" }));
  lists.openList("Yol");
  expect(nameNow()).toBe("Yol");
  await settle();
  expect(titleOf(nameNow(), "Gece")).toBe("Yol - Gece - ECA-BOT");
  lists.followTo("Uzun Yol");
  expect(nameNow()).toBe("Uzun Yol");
});

test("an address without a name leaves that of the menu", () => {
  lists.songs.answer = null;
  go(hrefOf("playlist"));
  lists.openList("");
  expect(nameNow()).toBe("Listeler");
});

test("a list of YouTube has the name of the page until its title is known", async () => {
  answer = { title: "Gece Yolu", link: "", songs: [], cut: false };
  go(hrefOf("collection", { ref: "a" }));
  openCollection("a");
  expect(nameNow()).toBe("Keşfet");
  await settle();
  expect(nameNow()).toBe("Gece Yolu");
  openCollection("b"); // the title of the one before is not said for another
  expect(nameNow()).toBe("Keşfet");
});

test("a list of YouTube can be without a title", () => {
  const list = { ref: "c", title: "", link: "", songs: [], cut: false };
  expect(nameOf(list)).toBe("Adsız liste");
  collection.answer = list;
  go(hrefOf("collection", { ref: "c" }));
  expect(nameNow()).toBe("Adsız liste");
});
