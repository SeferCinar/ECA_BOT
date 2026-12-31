// The statistics of a server.

import { get } from "./api";
import { live } from "./live.svelte";
import { Question } from "./question.svelte";
import { route } from "./route.svelte";
import type { Stats } from "./types";

export const PERIODS = {
  week: "7 gün",
  month: "30 gün",
  year: "1 yıl",
  all: "Tüm zamanlar",
};
export type Period = keyof typeof PERIODS;

export const stats = new Question<Stats>();

/** For an $effect: asks when the page is opened or the period is another one. While somebody looks
 * at it, it stays as it is. */
export function openStats(period: Period): void {
  const about = `${live.guild} ${route.entry} ${period}`;
  stats.ask(about, () => get(live.path(`/stats?period=${period}`)));
}

/** Which period the address means. */
export function periodIn(query: URLSearchParams): Period {
  const period = query.get("period") ?? "";
  return Object.hasOwn(PERIODS, period) ? (period as Period) : "month";
}
