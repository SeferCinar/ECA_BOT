import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { playOrPause } from "./act";
import { asks } from "./asks.svelte";
import { live } from "./live.svelte";
import { json } from "./testing";
import type { PlayerView } from "./types";

const fetch = vi.fn(async (_address: string, _options: RequestInit) => json({}));
const sent = () => fetch.mock.calls.map(([address]) => address);

const player = (state: PlayerView["state"], connected: boolean) =>
  ({ state, connected, waiting: 1 }) as unknown as PlayerView;

beforeEach(() => {
  fetch.mockClear();
  vi.stubGlobal("fetch", fetch);
  live.guild = "1";
  asks.clear();
});
afterEach(() => {
  live.player = null;
  vi.unstubAllGlobals();
});

test("without a voice channel the button asks for one and does not send what must fail", async () => {
  live.player = player("idle", false);
  await playOrPause();
  expect(asks.voice).toEqual({ why: "" });
  expect(sent()).toEqual([]);
});

test.each([
  ["idle", "resume"],
  ["paused", "resume"],
  ["playing", "pause"],
] as const)("in a voice channel %s becomes %s", async (state, action) => {
  live.player = player(state, true);
  await playOrPause();
  expect(sent()).toEqual([`/api/guilds/1/do/${action}`]);
  expect(asks.voice).toBeNull();
});
