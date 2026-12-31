import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { live } from "./live.svelte";
import { go, hrefOf } from "./route.svelte";
import { openStats, periodIn, stats } from "./stats.svelte";
import { json, stubHistory } from "./testing";

const settle = () => new Promise((resolve) => setTimeout(resolve));
const fetch = vi.fn(async (_address: string) => json({ plays: 1 }));

beforeEach(() => {
  stubHistory();
  vi.stubGlobal("fetch", fetch);
  fetch.mockClear();
  live.guild = "1";
});
afterEach(() => void vi.unstubAllGlobals());

test("the address tells the period, 30 days if it is none", () => {
  const of = (query: string) => periodIn(new URLSearchParams(query));
  expect(["period=week", "period=all", "", "period=day", "period=toString"].map(of)).toEqual([
    "week",
    "all",
    "month",
    "month",
    "month",
  ]);
});

test("asked once each time the page is opened, and for each period", async () => {
  go(hrefOf("stats"));
  openStats("month");
  await settle();
  live.changes.events++; // songs go on being played
  openStats("month");
  expect(fetch.mock.calls).toEqual([["/api/guilds/1/stats?period=month", expect.anything()]]);
  go(hrefOf("stats", { period: "week" }), true);
  openStats("week");
  expect(stats.isOpen).toBe(true);
  await settle();
  expect(fetch).toHaveBeenCalledTimes(2);
  go(hrefOf("stats", { period: "week" })); // opened anew
  openStats("week");
  expect(fetch).toHaveBeenCalledTimes(3);
});
