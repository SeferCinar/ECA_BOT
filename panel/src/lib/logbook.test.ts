import { beforeEach, expect, test, vi } from "vitest";
import { filterIn } from "./log";
import { live } from "./live.svelte";
import { Logbook } from "./logbook.svelte";
import { eventOf, json, storedOf } from "./testing";
import type { LiveEvent, Stored } from "./types";

const settle = () => new Promise((resolve) => setTimeout(resolve));
const ALL = filterIn(new URLSearchParams());
const messageOf = (id: number) => `m${id}`;
const row = (id: number) => storedOf(id, { ts: id, message: messageOf(id) });
const said = (id: number) => eventOf({ ts: id, message: messageOf(id) });

/** The log of the server: ids 1 to `last`, read as eca_bot/storage/events.py does. */
let last = 0;
let isDown = false;
const asked: URLSearchParams[] = [];
const fetch = vi.fn(async (address: string) => {
  const query = new URLSearchParams(address.split("?")[1]);
  asked.push(query);
  if (isDown) throw new TypeError("offline");
  const before = Number(query.get("before") ?? last + 1);
  const limit = Number(query.get("limit"));
  const events: Stored[] = [];
  for (let id = Math.min(before - 1, last); id > 0 && events.length < limit; id--) {
    events.push(row(id));
  }
  return json({ events });
});

let log: Logbook;
const shown = () => log.entries.map(({ ts }) => ts);
const numbers = (from: number, to: number) =>
  Array.from({ length: from - to + 1 }, (_, index) => from - index);

function happen(...events: LiveEvent[]) {
  live.events = [...live.events, ...events];
  log.hear(live.events);
}

beforeEach(() => {
  [last, isDown, asked.length] = [250, false, 0];
  vi.stubGlobal("fetch", fetch);
  live.guild = "1";
  live.events = [];
  log = new Logbook();
  return () => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  };
});

async function open() {
  log.open(ALL, 0);
  await settle();
}

test("pages come one after the other, up to the end", async () => {
  await open();
  expect(shown()).toEqual(numbers(250, 151));
  log.older();
  log.older();
  await settle();
  expect(asked.map((query) => query.get("before"))).toEqual([null, "151"]);
  log.older();
  await settle();
  expect(shown()).toEqual(numbers(250, 1));
  expect(log.hasMore).toBe(false);
  log.older();
  await settle();
  expect(asked).toHaveLength(3);
});

test("once it is not busy any more, the rows are there", async () => {
  // The page asks for the next ones at that moment.
  const rowsWhenIdle = async () => {
    for (let turn = 1; log.isBusy; turn++) await (turn % 100 ? Promise.resolve() : settle());
    return log.entries.length;
  };
  log.open(ALL, 0);
  expect(await rowsWhenIdle()).toBe(100);
  log.older();
  expect(await rowsWhenIdle()).toBe(200);
});

test("a live event is at the top, one that does not fit is not", async () => {
  await open();
  happen(said(251), eventOf({ ts: 252, level: "debug" }));
  expect(shown().slice(0, 2)).toEqual([251, 250]);
});

test("whoever has scrolled down is told how many are new", async () => {
  await open();
  log.follow(false);
  happen(said(251), said(252));
  expect(log.fresh).toBe(2);
  expect(shown()[0]).toBe(250);
  log.follow(true);
  expect(log.fresh).toBe(0);
  expect(shown().slice(0, 3)).toEqual([252, 251, 250]);
});

test("after a lost connection the gap is filled", async () => {
  await open();
  happen(said(251));
  last = 420;
  log.open(ALL, 1);
  await settle();
  expect(shown()).toEqual(numbers(420, 151));
  expect(asked.map((query) => query.get("limit"))).toEqual(["100", "200"]);
});

test("while somebody reads, the gap is filled above", async () => {
  await open();
  log.follow(false);
  last = 260;
  log.open(ALL, 1);
  await settle();
  expect([shown()[0], log.fresh]).toEqual([250, 10]);
});

test("a gap that is too large takes nothing from whoever reads", async () => {
  await open();
  log.follow(false);
  last = 5000;
  log.open(ALL, 1);
  await settle();
  expect(shown()).toEqual(numbers(250, 151));
  log.follow(true);
  await settle();
  expect(shown()).toEqual(numbers(5000, 4801));
  expect(log.hasMore).toBe(true);
});

test("what comes after such a gap asks for nothing until somebody is at the top", async () => {
  await open();
  log.follow(false);
  last = 5000;
  log.open(ALL, 1);
  await settle();
  expect(asked).toHaveLength(2);
  for (let id = 5001; id <= 5150; id++) {
    happen(said(id), eventOf({ ts: id, level: "debug" }));
    await settle();
  }
  log.older();
  await settle();
  expect(asked).toHaveLength(3); // the older page alone
  expect([shown()[0], log.fresh]).toEqual([250, 150]);
  last = 5150;
  log.follow(true);
  await settle();
  expect(asked).toHaveLength(4);
  expect(shown()).toEqual(numbers(5150, 4951));
});

test("after such a gap another lost connection asks once more", async () => {
  await open();
  log.follow(false);
  for (const state of [1, 2]) {
    last = 5000 * state;
    log.open(ALL, state);
    await settle();
  }
  expect(asked).toHaveLength(3);
});

test("a log that began anew takes the place of the old one", async () => {
  await open();
  last = 3;
  log.open(ALL, 1);
  await settle();
  expect(shown()).toEqual([3, 2, 1]);
  expect(log.hasMore).toBe(false);
});

test("no more than 1,000 rows, and the rest can be loaded again", async () => {
  last = 3000;
  await open();
  for (let page = 0; page < 12; page++) {
    log.older();
    await settle();
  }
  expect(shown()).toEqual(numbers(3000, 2001));
  expect(log.isFull).toBe(true);
  last = 3100;
  log.open(ALL, 1);
  await settle();
  expect(shown()).toEqual(numbers(3100, 2101));
  expect(log.hasMore).toBe(true);
});

test("live events are replaced by the stored ones from time to time", async () => {
  await open();
  for (let id = 251; id <= 460; id++) {
    last = id;
    happen(said(id));
  }
  await settle();
  expect(asked.length).toBeGreaterThan(1);
  expect(shown()).toEqual(numbers(460, 151));
  expect(log.entries.filter(({ id }) => id === null).length).toBeLessThan(100);
});

test("events that the server cannot store stay", async () => {
  await open();
  happen(said(251));
  log.open(ALL, 1);
  await settle();
  expect(shown()[0]).toBe(251);
});

test("another filter begins anew, and what was on its way is forgotten", async () => {
  log.open(ALL, 0);
  log.open({ ...ALL, level: "error" }, 0);
  expect(log.isLoaded).toBe(false);
  await settle();
  expect(asked.map((query) => query.get("level"))).toEqual(["info", "error"]);
  expect(log.entries).toHaveLength(100);
});

test("what came before the page was opened is asked for once", async () => {
  live.events = numbers(250, 1).reverse().map(said);
  log.open(ALL, 0);
  log.hear(live.events);
  await settle();
  expect(asked).toHaveLength(1);
  expect(shown()).toEqual(numbers(250, 151));
});

test("coming back to the page asks nothing and misses nothing", async () => {
  await open();
  live.events = [said(251)];
  log.open(ALL, 0);
  log.hear(live.events);
  await settle();
  expect(asked).toHaveLength(1);
  expect(shown()[0]).toBe(251);
  live.events = [said(900)]; // more than live.events holds
  last = 300;
  log.hear(live.events);
  await settle();
  expect(asked).toHaveLength(2);
});

test("a log that comes with the next connection has no failure any more", async () => {
  isDown = true;
  await open();
  isDown = false;
  log.open(ALL, 1); // connected again
  await settle();
  expect([log.isLoaded, log.failure]).toEqual([true, null]);
  log.older();
  await settle();
  expect(log.entries).toHaveLength(200);
});

test("a gap that cannot be filled is tried once more, then told", async () => {
  await open();
  vi.useFakeTimers();
  isDown = true;
  last = 260;
  log.open(ALL, 1);
  await vi.advanceTimersByTimeAsync(0);
  happen(said(261));
  await vi.advanceTimersByTimeAsync(1000);
  expect([asked.length, log.gapFailure]).toEqual([2, null]);
  await vi.advanceTimersByTimeAsync(60_000);
  expect(asked).toHaveLength(3);
  expect(log.gapFailure).not.toBeNull();
  expect(log.failure).toBeNull();
  happen(said(262));
  await vi.advanceTimersByTimeAsync(60_000);
  expect(asked).toHaveLength(3); // from now on by hand
  [isDown, last] = [false, 262];
  log.fill();
  await vi.advanceTimersByTimeAsync(0);
  expect(log.gapFailure).toBeNull();
  expect(shown()).toEqual(numbers(262, 63));
});

test("the second try can fill the gap", async () => {
  await open();
  vi.useFakeTimers();
  [isDown, last] = [true, 260];
  log.open(ALL, 1);
  await vi.advanceTimersByTimeAsync(0);
  isDown = false;
  await vi.advanceTimersByTimeAsync(60_000);
  expect([asked.length, log.gapFailure]).toEqual([3, null]);
  expect(shown()).toEqual(numbers(260, 61));
});

test("another filter has nothing to do with the gap of the one before", async () => {
  await open();
  vi.useFakeTimers();
  isDown = true;
  log.open(ALL, 1);
  await vi.advanceTimersByTimeAsync(0);
  isDown = false;
  log.open({ ...ALL, level: "error" }, 1);
  await vi.advanceTimersByTimeAsync(60_000);
  expect([asked.length, log.gapFailure]).toEqual([3, null]);
});

test("a failure is told, and tried again by hand only", async () => {
  isDown = true;
  await open();
  expect([log.isLoaded, log.failure !== null]).toEqual([false, true]);
  isDown = false;
  log.again();
  await settle();
  expect([log.isLoaded, log.failure]).toEqual([true, null]);
  isDown = true;
  log.older();
  await settle();
  log.older();
  await settle();
  expect(log.failure).not.toBeNull();
  expect(asked).toHaveLength(3);
  expect(log.entries).toHaveLength(100);
  isDown = false;
  log.again();
  await settle();
  expect(log.entries).toHaveLength(200);
});
