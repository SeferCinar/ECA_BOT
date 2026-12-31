import { expect, test } from "vitest";
import {
  clockOf,
  fadeOf,
  fadeSaid,
  lengthOf,
  lengthSaid,
  personOf,
  sizeOf,
  spanOf,
  timeOf,
  titleOf,
  whenOf,
} from "./format";

test("lengths", () => {
  expect(lengthOf(0)).toBe("0:00");
  expect(lengthOf(90.9)).toBe("1:30");
  expect(lengthOf(7100)).toBe("1:58:20");
  expect(lengthOf(-3)).toBe("0:00");
});

test("sizes of files", () => {
  expect([812, 2150, 1024 ** 2, 1.5 * 1024 ** 2].map(sizeOf)).toEqual([
    "812 B",
    "2,1 KB",
    "1 MB",
    "1,5 MB",
  ]);
});

test("times of day", () => {
  expect(timeOf(new Date(2026, 0, 1, 9, 5).getTime())).toBe("09:05");
  expect(timeOf(new Date(2026, 0, 1, 22, 43, 59).getTime())).toBe("22:43");
});

test("when something was: a day that is near by its name", () => {
  const now = new Date(2026, 11, 27, 0, 30).getTime();
  expect(whenOf(new Date(2026, 11, 27, 0, 5).getTime(), now)).toBe("bugün 00:05");
  expect(whenOf(new Date(2026, 11, 26, 0, 5).getTime(), now)).toBe("dün 00:05");
  expect(whenOf(new Date(2026, 11, 25, 23, 59).getTime(), now)).toBe("25 Ara 23:59");
  expect(whenOf(new Date(2025, 11, 31, 9, 0).getTime(), now)).toBe("31 Ara 2025 09:00");
  // The clock of the bot may be a little ahead.
  expect(whenOf(new Date(2026, 11, 28, 0, 1).getTime(), now)).toBe("28 Ara 00:01");
});

test("who added a song", () => {
  expect(personOf("Ayşe")).toBe("Ayşe");
  expect(personOf("Autoplay", false)).toBe("Autoplay"); // somebody of that name
  expect(personOf("Autoplay", true)).toBeNull();
  expect(personOf("Autoplay")).toBeNull(); // the history has only the name
});

test("the time of day to the second", () => {
  expect(clockOf(new Date(2026, 0, 1, 9, 5, 7, 999).getTime())).toBe("09:05:07");
});

test("how long something took", () => {
  const spans = [0.04, 0.84, 3, 9.96, 12.4, 59.7, 65, 120, 3725, -1].map(spanOf);
  expect(spans).toEqual([
    "0 sn",
    "0,8 sn",
    "3 sn",
    "10 sn",
    "12 sn",
    "1 dk",
    "1 dk 5 sn",
    "2 dk",
    "1 sa 2 dk",
    "0 sn",
  ]);
});

test("a screen reader is told lengths in words", () => {
  expect(lengthSaid(0)).toBe("0 saniye");
  expect(lengthSaid(42.9)).toBe("42 saniye");
  expect(lengthSaid(60)).toBe("1 dakika");
  expect(lengthSaid(90)).toBe("1 dakika 30 saniye");
  expect(lengthSaid(3600)).toBe("1 saat");
  expect(lengthSaid(7105)).toBe("1 saat 58 dakika 25 saniye");
  expect(lengthSaid(-3)).toBe("0 saniye");
  expect([fadeOf(5), fadeSaid(5)]).toEqual(["5 sn", "5 saniye"]);
  expect([fadeOf(0), fadeSaid(0)]).toEqual(["kapalı", "kapalı"]);
});

test("the title of the window says the page and the song", () => {
  expect(titleOf("Çal", "Gece")).toBe("Çal - Gece - ECA-BOT");
  expect(titleOf("Loglar", "Gece")).toBe("Loglar - Gece - ECA-BOT");
  expect(titleOf("Loglar", undefined)).toBe("Loglar - ECA-BOT");
});
