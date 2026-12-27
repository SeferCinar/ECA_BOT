import { expect, test } from "vitest";
import { needsClock, positionAt, startTimes } from "./clock";
import { itemOf, playerOf } from "./testing";

const NOW = 1_000_000;

test("advances only while playing", () => {
  const player = playerOf({ position: 0, rate: 1.25 });
  expect(positionAt(player, NOW, NOW + 4000)).toBe(5);
  for (const state of ["paused", "preparing", "reconnecting", "idle"] as const) {
    expect(positionAt({ ...player, state, position: 7 }, NOW, NOW + 4000)).toBe(7);
  }
});

test("does not pass the end of the song", () => {
  expect(positionAt(playerOf({ position: 198 }), NOW, NOW + 60_000)).toBe(200);
  const stream = playerOf({ position: 198, current: itemOf("live", null) });
  expect(positionAt(stream, NOW, NOW + 60_000)).toBe(258);
});

test("does not run backwards when the clock of the computer was put back", () => {
  expect(positionAt(playerOf({ position: 10 }), NOW, NOW - 5000)).toBe(10);
});

test("start times of the queue", () => {
  const queue = [itemOf("a", 100), itemOf("b", 200)];
  const player = playerOf({ position: 140 });
  expect(startTimes(player, queue, NOW, NOW)).toEqual([NOW + 60_000, NOW + 160_000]);
  // Time passes, the moment stays.
  expect(startTimes(player, queue, NOW, NOW + 9000)).toEqual([NOW + 60_000, NOW + 160_000]);
});

test("start times with a filter and crossfade", () => {
  const queue = [itemOf("a", 100), itemOf("b", 200)];
  const player = playerOf({ position: 140, rate: 1.25, crossfade: 5 });
  expect(startTimes(player, queue, NOW, NOW)).toEqual([NOW + 43_000, NOW + 118_000]);
});

test("short songs do not fade, like in the player", () => {
  const player = playerOf({ position: 140, crossfade: 5 });
  const queue = [itemOf("a", 20), itemOf("b", 200)];
  expect(startTimes(player, queue, NOW, NOW)).toEqual([NOW + 60_000, NOW + 80_000]);
});

test("no start times when nobody knows them", () => {
  const queue = [itemOf("a", 100), itemOf("b", 200)];
  const none = [null, null];
  expect(startTimes(playerOf({ state: "paused" }), queue, NOW, NOW)).toEqual(none);
  expect(startTimes(playerOf({ loop: "song" }), queue, NOW, NOW)).toEqual(none);
  expect(startTimes(playerOf({ current: null, state: "idle" }), queue, NOW, NOW)).toEqual(none);
  expect(startTimes(playerOf({ current: itemOf("x", null) }), queue, NOW, NOW)).toEqual(none);
});

test("a song of unknown length has a start time, those after it have none", () => {
  const queue = [itemOf("a", 100), itemOf("live", null), itemOf("b", 200)];
  expect(startTimes(playerOf({ position: 140 }), queue, NOW, NOW)).toEqual([
    NOW + 60_000,
    NOW + 160_000,
    null,
  ]);
});

test("the clock only runs for what changes with time", () => {
  const job = { name: "resolve", title: null, seconds: 1 };
  const jobs = (count: number) => ({ running: Array(count).fill(job), saving: [], last_error: null });
  expect(needsClock("open", playerOf(), jobs(0))).toBe(true);
  expect(needsClock("open", playerOf({ state: "preparing" }), jobs(0))).toBe(true);
  expect(needsClock("open", playerOf({ state: "paused" }), jobs(1))).toBe(true);
  expect(needsClock("open", playerOf({ state: "paused" }), jobs(0))).toBe(false);
  expect(needsClock("open", null, null)).toBe(false);
  // Nobody knows whether they still run.
  expect(needsClock("lost", playerOf({ state: "preparing" }), jobs(1))).toBe(false);
  expect(needsClock("lost", playerOf(), jobs(1))).toBe(true);
});
