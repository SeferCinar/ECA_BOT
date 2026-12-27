import { expect, test } from "vitest";
import { lengthOf, timeOf } from "./format";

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
