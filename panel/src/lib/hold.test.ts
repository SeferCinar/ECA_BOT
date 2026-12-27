import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Hold } from "./hold.svelte";

let song: string;
let isHere: boolean;
let answer: (_: boolean) => void;
const send = vi.fn((_: number) => new Promise((resolve) => (answer = resolve)));
let hold: Hold;

beforeEach(() => {
  vi.useFakeTimers();
  send.mockClear();
  song = "a";
  isHere = true;
  hold = new Hold({ of: () => song, isHere: () => isHere, send });
});
afterEach(() => void vi.useRealTimers());

test("is sent once, when it is let go", async () => {
  hold.take(10);
  hold.take(20);
  expect(hold.value).toBe(20);
  expect(send).not.toHaveBeenCalled();
  void hold.release();
  void hold.release(); // "change" and "blur" both say so
  await vi.advanceTimersByTimeAsync(0);
  expect(send.mock.calls).toEqual([[20]]);

  expect(hold.value).toBe(20); // until the server has it
  answer(true);
  await vi.advanceTimersByTimeAsync(1000);
  expect(hold.value).toBeNull();
});

test("a place in the old song is not sent to the new one", async () => {
  hold.take(100);
  song = "b";
  expect(hold.value).toBeNull();
  hold.take(110); // still the same grip
  expect(hold.value).toBeNull();
  await hold.release();
  expect(send).not.toHaveBeenCalled();

  hold.take(5);
  expect(hold.value).toBe(5);
  void hold.release();
  await vi.advanceTimersByTimeAsync(0);
  expect(send.mock.calls).toEqual([[5]]);
});

test("a slider that goes away sends nothing", async () => {
  hold.take(100);
  const done = hold.release(); // the browser says "blur" first, and only then it is gone
  isHere = false;
  await done;
  expect(send).not.toHaveBeenCalled();
});

test("taken again before the answer, it stays where it is", async () => {
  hold.take(10);
  void hold.release();
  await vi.advanceTimersByTimeAsync(0);
  hold.take(30);
  answer(true);
  await vi.advanceTimersByTimeAsync(1000);
  expect(hold.value).toBe(30);
});
