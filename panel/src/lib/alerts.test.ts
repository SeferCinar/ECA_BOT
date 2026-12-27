import { expect, test } from "vitest";
import { alertsOf } from "./alerts";

const fine = { status: "open", outdated: false, guild: "1", discord: true, health: null } as const;
const cookies = { present: true, changed_at: null, state: null };
const health = { problem: "cookies", since: 5, text: "🍪 Geçersiz.", cookies };
const titles = (state: Partial<Parameters<typeof alertsOf>[0]>) =>
  alertsOf({ ...fine, ...state }).map(({ id }) => id);

test("nothing is wrong", () => {
  expect(titles({})).toEqual([]);
  expect(titles({ health: { ...health, problem: null }, discord: null })).toEqual([]);
});

test("the most important comes first", () => {
  expect(titles({ outdated: true, health, discord: false })).toEqual([
    "discord",
    "youtube",
    "outdated",
  ]);
});

test("without a connection nobody knows how the rest is", () => {
  expect(titles({ status: "lost", health, discord: false, outdated: true })).toEqual(["lost"]);
  expect(titles({ status: "expired", health })).toEqual(["expired"]);
});

test("without a server the page itself tells about Discord", () => {
  expect(titles({ guild: "0", discord: false })).toEqual([]);
});

test("the problem with YouTube has the words of the bot, and leads to the cookies", () => {
  const [alert] = alertsOf({ ...fine, health });
  expect(alert).toMatchObject({ since: 5000, details: "🍪 Geçersiz." });
  expect(alert?.link?.href).toBe("#/settings?section=cookies");
});
