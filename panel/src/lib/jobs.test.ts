import { expect, test } from "vitest";
import { elapsedOf, JOBS, jobOf } from "./jobs";

const client = import.meta.glob<string>("../../../eca_bot/youtube/client.py", {
  query: "?raw",
  import: "default",
  eager: true,
});

test("every job of the bot has words", () => {
  const source = Object.values(client).join();
  const names = [...source.matchAll(/self\._run\("(\w+)"/g)].map(([, name]) => name);
  expect(Object.keys(JOBS).sort()).toEqual(names.sort());
  expect(jobOf("new")).toBe("YouTube işi: new");
});

test("a job goes on from when the bot told of it", () => {
  expect(elapsedOf(3.4, 10_000, 12_500)).toBe("5 sn");
  expect(elapsedOf(3.4, 10_000, 9_000)).toBe("3 sn"); // the clock of the page stood still
  expect(elapsedOf(65, 0, 0)).toBe("1 dk 5 sn");
});
