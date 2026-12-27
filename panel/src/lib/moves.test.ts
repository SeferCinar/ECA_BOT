import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Moves } from "./moves.svelte";

const listOf = (ids: string) => [...ids].map((id) => ({ id }));
const seen = (moves: Moves, ids: string) =>
  moves
    .over(listOf(ids))
    .map((entry) => entry.id)
    .join("");

/** A request that is answered when the test says so. */
function request() {
  let answer = (_: boolean) => {};
  const answered = new Promise<boolean>((resolve) => (answer = resolve));
  return { send: () => answered, answer };
}

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

test("shows the new order at once, also over a list that comes in between", async () => {
  const moves = new Moves();
  const { send, answer } = request();
  const done = moves.make({ id: "c", before: "a" }, send);
  expect(seen(moves, "abc")).toBe("cab");
  moves.arrived(); // the queue changed for another reason
  expect(seen(moves, "abcd")).toBe("cabd");

  answer(true);
  await done;
  expect(seen(moves, "abcd")).toBe("cabd"); // the list of the server is still on its way
  moves.arrived();
  expect(seen(moves, "bcad")).toBe("bcad"); // whatever it says now, counts
});

test("goes back when the server refuses", async () => {
  const moves = new Moves();
  const { send, answer } = request();
  const done = moves.make({ id: "c", before: "a" }, send);
  answer(false);
  await done;
  expect(seen(moves, "abc")).toBe("abc");
});

test("ends also if the list came before the answer", async () => {
  const moves = new Moves();
  await moves.make({ id: "c", before: "a" }, async () => true);
  await vi.advanceTimersByTimeAsync(1000);
  expect(seen(moves, "abc")).toBe("abc");
});

test("several at a time", async () => {
  const moves = new Moves();
  const first = request();
  const second = request();
  void moves.make({ id: "c", before: "a" }, first.send);
  void moves.make({ id: "a", before: null }, second.send);
  expect(seen(moves, "abc")).toBe("cba");
  first.answer(false);
  await vi.advanceTimersByTimeAsync(0);
  expect(seen(moves, "abc")).toBe("bca");
});
