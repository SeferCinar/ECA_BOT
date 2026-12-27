import { beforeEach, expect, test, vi } from "vitest";
import { files, folder, openFolder } from "./folder.svelte";
import { live } from "./live.svelte";
import { json } from "./testing";

const fetch = vi.fn(async (_address: string) => json({ names: ["a.mp3"] }));
const settle = () => new Promise((resolve) => setTimeout(resolve));
const asked = () => fetch.mock.calls.map(([address]) => address.split("?")[1]);

beforeEach(() => {
  fetch.mockClear();
  vi.stubGlobal("fetch", fetch);
  live.guild = "1";
  return () => vi.unstubAllGlobals();
});

test("a new file is found, but nothing moves for whoever has gone further down", async () => {
  folder.q = "50% &";
  openFolder();
  await settle();
  live.changes.library++;
  openFolder();
  expect(files.answer).not.toBeNull();
  await settle();
  folder.most += 100;
  live.changes.library++;
  openFolder();
  expect(asked()).toEqual(Array(2).fill("q=50%25+%26"));
});

test("another search begins at the top", async () => {
  folder.most = 500;
  folder.find("yol");
  openFolder();
  expect(folder.most).toBeLessThan(500);
  expect(asked()).toEqual(["q=yol"]);
});
