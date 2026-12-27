import { afterEach, expect, test, vi } from "vitest";
import { untilTomorrow } from "./clock";
import { whenOf } from "./format";
import { live } from "./live.svelte";
import { now } from "./now.svelte";

afterEach(() => {
  live.ahead = 0;
  vi.useRealTimers();
});

test("times of the bot are compared with its own clock", () => {
  live.ahead = 90_000;
  expect(now.ofBot - now.moment).toBe(90_000);
});

test("today is that of the bot, and stays the same all day", () => {
  const { today } = now;
  expect(new Date(today).toDateString()).toBe(new Date(now.moment).toDateString());
  live.ahead = 1;
  expect(now.today).toBe(today);
  live.ahead = 24 * 3600 * 1000;
  expect(whenOf(now.ofBot, now.today)).toMatch(/^bugün /);
  expect(whenOf(now.moment, now.today)).toMatch(/^dün /);
});

test("how long this day still lasts", () => {
  expect(untilTomorrow(new Date(2026, 11, 27, 23, 59, 50).getTime())).toBe(10_000);
  expect(untilTomorrow(new Date(2026, 11, 31).getTime())).toBe(24 * 3600 * 1000);
});
