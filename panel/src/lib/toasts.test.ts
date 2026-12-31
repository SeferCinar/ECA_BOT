import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { dismiss, markTold, say, toasts, toastsFor } from "./toasts.svelte";

const texts = (isKnown: boolean) => toastsFor(isKnown).map(({ text }) => text);

beforeEach(() => void vi.useFakeTimers());
afterEach(() => {
  toasts.shown.forEach(({ id }) => dismiss(id));
  vi.useRealTimers();
});

test("a new message waits until its place is known", () => {
  say("a");
  expect(texts(false)).toEqual([]);
  expect(texts(true)).toEqual(["a"]);
});

test("what was told already is in a new place at once, what is new waits there", () => {
  say("a");
  markTold(toastsFor(true));
  say("b");
  expect(texts(false)).toEqual(["a"]);
  markTold(toastsFor(false));
  expect(texts(false)).toEqual(["a"]); // "b" was not shown, so it is not told
  expect(texts(true)).toEqual(["a", "b"]);
});

test("an empty place forgets nothing", () => {
  say("a");
  markTold(toastsFor(true));
  markTold([]);
  expect(texts(false)).toEqual(["a"]);
});
