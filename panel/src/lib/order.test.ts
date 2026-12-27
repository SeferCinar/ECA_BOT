import { expect, test } from "vitest";
import { movedTo, placeOf, shiftOf, targetOf, withMove } from "./order";

const listOf = (ids: string) => [...ids].map((id) => ({ id }));
const idsOf = (list: { id: string }[]) => list.map((item) => item.id).join("");

test("the place under the middle of the dragged row", () => {
  expect(targetOf(0, 50, 5)).toBe(0);
  expect(targetOf(24, 50, 5)).toBe(0);
  expect(targetOf(26, 50, 5)).toBe(1);
  expect(targetOf(-300, 50, 5)).toBe(0);
  expect(targetOf(9000, 50, 5)).toBe(4);
});

test("rows between make room", () => {
  const down = [0, 1, 2, 3, 4].map((index) => shiftOf(index, 1, 3, 50));
  expect(down).toEqual([0, 0, -50, -50, 0]);
  const up = [0, 1, 2, 3, 4].map((index) => shiftOf(index, 3, 1, 50));
  expect(up).toEqual([0, 50, 50, 0, 0]);
});

test("moving within a list", () => {
  expect(idsOf(movedTo(listOf("abcd"), 0, 2))).toBe("bcad");
  expect(idsOf(movedTo(listOf("abcd"), 3, 0))).toBe("dabc");
});

test("a move over a list that may be another one by now", () => {
  expect(idsOf(withMove(listOf("abcd"), { id: "d", before: "b" }))).toBe("adbc");
  expect(idsOf(withMove(listOf("abcd"), { id: "a", before: null }))).toBe("bcda");
  expect(idsOf(withMove(listOf("adbc"), { id: "d", before: "b" }))).toBe("adbc"); // done already
  expect(idsOf(withMove(listOf("abc"), { id: "x", before: "b" }))).toBe("abc");
  expect(idsOf(withMove(listOf("abc"), { id: "a", before: "x" }))).toBe("abc");
});

// `seen` is the list as it was dragged in, `now` what the queue is at the drop.
const place = (seen: string, from: number, to: number, now: string) =>
  placeOf(listOf(seen), from, to, listOf(now));

test("the place of a drop", () => {
  expect(place("abcd", 3, 1, "abcd")).toEqual({ id: "d", before: "b" });
  expect(place("abcd", 0, 2, "abcd")).toEqual({ id: "a", before: "d" });
  expect(place("abcd", 0, 3, "abcd")).toEqual({ id: "a", before: null });
});

test("the place of a drop when others changed the queue meanwhile", () => {
  // The song it was dropped in front of is gone: the next one that is left counts.
  expect(place("abcd", 3, 0, "bcd")).toEqual({ id: "d", before: "b" });
  // Dropped at the end, but others added songs: it stays behind its neighbour.
  expect(place("abc", 0, 2, "abcxy")).toEqual({ id: "a", before: "x" });
  // None of the others is left.
  expect(place("abc", 0, 1, "axy")).toEqual({ id: "a", before: null });
  // The dragged one is gone. It is sent all the same: the server says why not.
  expect(place("abc", 0, 1, "bc")).toEqual({ id: "a", before: "c" });
});
