import { expect, test } from "vitest";
import { Steady } from "./steady";

const idle = { of: "a", isHeld: false, hasFocus: false };

test("without the focus the value goes on", () => {
  const steady = new Steady();
  expect([1, 2, 3].map((value) => steady.next(value, idle))).toEqual([1, 2, 3]);
});

test("with the focus it stays as it was then", () => {
  const steady = new Steady();
  steady.next(5, idle);
  const focused = { ...idle, hasFocus: true };
  expect([5, 6, 7].map((value) => steady.next(value, focused))).toEqual([5, 5, 5]);
  expect(steady.next(8, idle)).toBe(8);
});

test("a hand moves it, and it stays where the hand let go", () => {
  const steady = new Steady();
  const focused = { ...idle, hasFocus: true };
  steady.next(5, idle);
  expect(steady.next(6, { ...focused, isHeld: true })).toBe(6);
  expect(steady.next(40, { ...focused, isHeld: true })).toBe(40);
  expect(steady.next(41, focused)).toBe(40);
});

test("another song is told once", () => {
  const steady = new Steady();
  steady.next(90, idle);
  const next = { of: "b", isHeld: false, hasFocus: true };
  expect([0, 1, 2].map((value) => steady.next(value, next))).toEqual([0, 0, 0]);
});
