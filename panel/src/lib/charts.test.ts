import { describe, expect, test } from "vitest";
import {
  barsOf,
  heatText,
  indexAt,
  levelOf,
  mostOf,
  sliceName,
  stepOf,
  summaryOf,
} from "./charts";
import type { Slice } from "./types";

const slices = (...seconds: number[]): Slice[] =>
  seconds.map((value, day) => ({ start: Date.UTC(2026, 11, 23 + day) / 1000, seconds: value }));

test("a level tells how near a count is to the highest one", () => {
  expect([0, 1, 25, 26, 50, 75, 76, 100].map((count) => levelOf(count, 100))).toEqual([
    0, 1, 1, 2, 2, 3, 4, 4,
  ]);
});

test("even a single song is no empty cell, and nothing at all is one", () => {
  expect(levelOf(1, 100_000)).toBe(1);
  expect(levelOf(1, 1)).toBe(4);
  expect(levelOf(0, 0)).toBe(0);
});

describe("bars", () => {
  test("stand side by side on the lower edge, the highest one as high as there is room", () => {
    const [first, second] = barsOf(slices(1800, 3600), 60, 100);
    expect(first).toEqual({ x: 1, y: 50, width: 28, height: 50 });
    expect(second).toEqual({ x: 31, y: 0, width: 28, height: 100 });
  });

  test("none is without height, unless nothing was heard", () => {
    const bars = barsOf(slices(1, 0, 360_000), 90, 100);
    expect(bars.map((bar) => bar.height)).toEqual([3, 0, 100]);
    expect(bars[0]!.y).toBe(97);
  });

  test("without any song there is nothing to divide by", () => {
    expect(barsOf(slices(0, 0), 60, 100).map((bar) => [bar.y, bar.height])).toEqual([
      [100, 0],
      [100, 0],
    ]);
    expect(barsOf([], 60, 100)).toEqual([]);
    expect(barsOf(slices(5), 0, 100)[0]!.width).toBe(0); // before the page is laid out
  });

  test("one alone does not fill the page, and very many can still be told apart", () => {
    expect(barsOf(slices(5), 600, 100)).toEqual([{ x: 280, y: 0, width: 40, height: 100 }]);
    const many = barsOf(slices(...Array(300).fill(5)), 300, 100);
    expect(many[1]!.x - many[0]!.x).toBeCloseTo(1);
    expect(many[0]!.width).toBeLessThan(1);
    expect(many[0]!.width).toBeGreaterThan(0.5);
  });
});

test("the highest one, the first of equal ones", () => {
  expect(mostOf([0, 3, 7, 7])).toBe(2);
  expect(mostOf([0, 0])).toBe(0);
});

test("what is under the pointer", () => {
  expect([-5, 0, 24, 25, 99, 100, 140].map((x) => indexAt(x, 100, 4))).toEqual([
    0, 0, 0, 1, 3, 3, 3,
  ]);
  expect(indexAt(5, 0, 4)).toBe(0);
});

test("the arrow keys go through a chart and stop at its sides", () => {
  expect(stepOf("ArrowRight", 0, 7)).toBe(1);
  expect(stepOf("ArrowRight", 6, 7)).toBe(6);
  expect(stepOf("ArrowLeft", 0, 7)).toBe(0);
  expect([stepOf("Home", 3, 7), stepOf("End", 3, 7)]).toEqual([0, 6]);
  expect([stepOf("a", 3, 7), stepOf("ArrowUp", 3, 7)]).toEqual([null, null]);
});

test("in several rows they also go up and down, and Home stays in its row", () => {
  expect([stepOf("ArrowDown", 5, 168, 24), stepOf("ArrowUp", 29, 168, 24)]).toEqual([29, 5]);
  expect([stepOf("ArrowDown", 150, 168, 24), stepOf("ArrowUp", 5, 168, 24)]).toEqual([150, 5]);
  expect([stepOf("ArrowRight", 23, 168, 24), stepOf("ArrowLeft", 24, 168, 24)]).toEqual([23, 24]);
  expect([stepOf("Home", 30, 168, 24), stepOf("End", 30, 168, 24)]).toEqual([24, 47]);
});

test("days and months have Turkish names", () => {
  const start = new Date(2026, 11, 23).getTime() / 1000;
  expect(sliceName({ start, seconds: 0 }, "day")).toBe("23 Aralık");
  const month = new Date(2026, 11, 1).getTime() / 1000;
  expect(sliceName({ start: month, seconds: 0 }, "month")).toBe("Aralık 2026");
});

test("a day keeps its name if this browser is elsewhere", () => {
  const start = new Date(2026, 11, 1).getTime() / 1000;
  for (const hours of [-11, 11]) {
    expect(sliceName({ start: start + hours * 3600, seconds: 0 }, "day")).toBe("1 Aralık");
    expect(sliceName({ start: start + hours * 3600, seconds: 0 }, "month")).toBe("Aralık 2026");
  }
});

test("an hour of the week in words", () => {
  expect(heatText(6, 21, 14)).toBe("Pazar 21.00: 14 şarkı");
  expect(heatText(0, 3, 0)).toBe("Pazartesi 03.00: şarkı yok");
});

test("everything in a sentence", () => {
  const of = (plays: number, autoplay: number) => summaryOf({ plays, autoplay, listened: 34_800 });
  expect(of(142, 26)).toBe("142 şarkı, 9 sa 40 dk. Şarkıların %18'ini autoplay seçti.");
  expect(of(1420, 0)).toBe("1.420 şarkı, 9 sa 40 dk.");
  expect(of(3, 3)).toBe("3 şarkı, 9 sa 40 dk. Hepsini autoplay seçti.");
  expect(of(1000, 1)).toMatch(/Şarkıların %1'den azını autoplay seçti\.$/);
  expect(of(1000, 999)).toMatch(/%99'unu/); // not all of them
});

test("the ending fits the number", () => {
  const share = (percent: number) => /%\d+'\S+/.exec(summaryOf({ plays: 100, autoplay: percent, listened: 0 }))![0];
  expect([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 20, 30, 40, 50, 60, 70, 80, 90].map(share)).toEqual([
    "%1'ini", "%2'sini", "%3'ünü", "%4'ünü", "%5'ini", "%6'sını", "%7'sini", "%8'ini", "%9'unu",
    "%10'unu", "%20'sini", "%30'unu", "%40'ını", "%50'sini", "%60'ını", "%70'ini", "%80'ini", "%90'ını",
  ]); // prettier-ignore
});
