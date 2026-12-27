import { afterEach, expect, test, vi } from "vitest";
import { eachDay, untilTomorrow } from "./clock";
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

const at = (day: number, hour: number, minute = 0, second = 0) =>
  new Date(2026, 11, day, hour, minute, second).getTime();
const HOUR = 3600_000;

/** What runClock() does as long as somebody sees a day. `days` are those that it has told. */
function watch(ahead = 0) {
  const days: number[] = [];
  let stop = () => {};
  const begin = (ahead: number) => {
    stop();
    stop = eachDay(() => days.push(new Date().getDate()), ahead);
  };
  begin(ahead);
  return { days, begin, stop: () => stop() };
}

test("a new day begins at midnight, and the next one too", async () => {
  vi.useFakeTimers({ now: at(27, 23) });
  const { days, stop } = watch();
  await vi.advanceTimersByTimeAsync(HOUR + 1000);
  expect(days).toEqual([27, 28]);
  await vi.advanceTimersByTimeAsync(24 * HOUR);
  expect(days).toEqual([27, 28, 29]);
  stop();
  expect(vi.getTimerCount()).toBe(0);
});

test("the clock of the bot says when", async () => {
  vi.useFakeTimers({ now: at(27, 22) });
  const { days, stop } = watch(HOUR);
  await vi.advanceTimersByTimeAsync(HOUR + 1000);
  expect(days).toHaveLength(2);
  stop();
});

test("the clock of the device can be set back during the day", async () => {
  vi.useFakeTimers({ now: at(27, 22) });
  const { days, stop } = watch();
  vi.setSystemTime(at(27, 21, 59, 59));
  await vi.advanceTimersByTimeAsync(2 * HOUR + 500); // the timer is over, the day is not
  expect(new Set(days)).toEqual(new Set([27]));
  await vi.advanceTimersByTimeAsync(2000);
  expect(days.at(-1)).toBe(28);
  stop();
});

test("a new connection after midnight comes before the timer that is overdue", () => {
  vi.useFakeTimers({ now: at(27, 23) });
  const { days, begin, stop } = watch();
  vi.setSystemTime(at(28, 7)); // it slept, and no timer has come yet
  begin(40); // the clock of the bot is told anew
  expect(days).toEqual([27, 28]);
  expect(vi.getTimerCount()).toBe(1);
  stop();
});
