// What the charts of the statistics draw and say.

import { spanOf } from "./format";
import type { Slice, Stats } from "./types";

export interface Bar {
  x: number;
  y: number;
  width: number;
  height: number;
}

const LOWEST = 3; // px, of a bar for the shortest time
const WIDEST = 40; // px, of a bar if there are few
const HALF_DAY = 12 * 3600;

const DAY = new Intl.DateTimeFormat("tr", { day: "numeric", month: "long" });
const MONTH = new Intl.DateTimeFormat("tr", { month: "long", year: "numeric" });
const NUMBER = new Intl.NumberFormat("tr");
/** As the bot counts them. */
export const WEEKDAYS = [
  "Pazartesi",
  "Salı",
  "Çarşamba",
  "Perşembe",
  "Cuma",
  "Cumartesi",
  "Pazar",
];
export const HOURS = 24;

/** From 0 for nothing to 4 for near the most. Whatever is there is at least 1. */
export function levelOf(count: number, most: number): 0 | 1 | 2 | 3 | 4 {
  return count ? (Math.ceil((count / most) * 4) as 1 | 2 | 3 | 4) : 0;
}

/** One for each day or month. They share the width evenly, see indexAt(). */
export function barsOf(timeline: Slice[], width: number, height: number): Bar[] {
  const most = Math.max(...timeline.map((slice) => slice.seconds));
  const room = width / timeline.length;
  const wide = Math.min(room - Math.min(2, room * 0.3), WIDEST);
  return timeline.map(({ seconds }, index) => {
    const high = seconds ? Math.max(LOWEST, (seconds / most) * height) : 0;
    return { x: room * index + (room - wide) / 2, y: height - high, width: wide, height: high };
  });
}

/** Where the highest one is. */
export function mostOf(counts: number[]): number {
  return counts.indexOf(Math.max(...counts));
}

/** Which of `count` parts of a width is at `x`. */
export function indexAt(x: number, width: number, count: number): number {
  return width ? Math.min(count - 1, Math.max(0, Math.floor((x / width) * count))) : 0;
}

/** Where a key leads to from `index`. Null: it is none for a chart. */
export function stepOf(key: string, index: number, count: number, columns = count): number | null {
  const first = index - (index % columns);
  const last = first + columns - 1;
  if (key === "ArrowLeft") return Math.max(first, index - 1);
  if (key === "ArrowRight") return Math.min(last, index + 1);
  if (key === "Home") return first;
  if (key === "End") return last;
  if (columns === count) return null;
  if (key === "ArrowUp") return index < columns ? index : index - columns;
  if (key === "ArrowDown") return index + columns < count ? index + columns : index;
  return null;
}

/** "23 Aralık" or "Aralık 2026". It begins at midnight where the bot is: some hours later it is
 * the same day wherever this browser is. */
export function sliceName({ start }: Slice, unit: "day" | "month"): string {
  return (unit === "day" ? DAY : MONTH).format((start + HALF_DAY) * 1000);
}

export function hourName(hour: number): string {
  return `${String(hour).padStart(2, "0")}.00`;
}

/** "Pazar 21.00: 14 şarkı". `day`: 0 is Monday. */
export function heatText(day: number, hour: number, count: number): string {
  return `${WEEKDAYS[day]} ${hourName(hour)}: ${count ? `${numberOf(count)} şarkı` : "şarkı yok"}`;
}

/** 1420 -> "1.420" */
export function numberOf(count: number): string {
  return NUMBER.format(count);
}

/** "142 şarkı, 9 sa 40 dk. Şarkıların %18'ini autoplay seçti." */
export function summaryOf(stats: Pick<Stats, "plays" | "listened" | "autoplay">): string {
  const { plays, listened, autoplay } = stats;
  const text = `${numberOf(plays)} şarkı, ${spanOf(Math.round(listened))}.`;
  if (!autoplay) return text;
  if (autoplay === plays) return `${text} Hepsini autoplay seçti.`;
  const percent = Math.min(99, Math.round((autoplay / plays) * 100));
  const share = percent ? `%${percent}'${ENDINGS[percent % 10] ?? TENS[percent / 10]}` : "%1'den azını";
  return `${text} Şarkıların ${share} autoplay seçti.`;
}

// By how the last word of the number sounds: "sekiz-ini", "yirmi-sini".
const ENDINGS = [null, "ini", "sini", "ünü", "ünü", "ini", "sını", "sini", "ini", "unu"];
const TENS = ["", "unu", "sini", "unu", "ını", "sini", "ını", "ini", "ini", "ını"];
