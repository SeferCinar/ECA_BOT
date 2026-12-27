import { expect, test } from "vitest";
import { addedBy, lengthOf, timeOf, whenOf } from "./format";

test("lengths", () => {
  expect(lengthOf(0)).toBe("0:00");
  expect(lengthOf(90.9)).toBe("1:30");
  expect(lengthOf(7100)).toBe("1:58:20");
  expect(lengthOf(-3)).toBe("0:00");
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
  expect(addedBy("Ayşe")).toBe("ekleyen Ayşe");
  expect(addedBy("Autoplay", false)).toBe("ekleyen Autoplay"); // somebody of that name
  expect(addedBy("Autoplay", true)).toBe("autoplay");
  expect(addedBy("Autoplay")).toBe("autoplay"); // the history has only the name
});
