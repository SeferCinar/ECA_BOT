// What the bot asks YouTube for right now.

import { spanOf } from "./format";

/** By the names of eca_bot/youtube/client.py; jobs.test.ts checks that none is missing. */
export const JOBS: Record<string, string> = {
  resolve: "Şarkı YouTube'dan alınıyor",
  search: "YouTube'da şarkı aranıyor",
  collection: "YouTube'dan liste alınıyor",
  home: "Keşfet yükleniyor",
  find: "Keşfet'te aranıyor",
  lyrics: "Sözler aranıyor",
  related: "Autoplay benzer şarkı arıyor",
  check: "YouTube erişimi deneniyor",
};

export function jobOf(name: string): string {
  return JOBS[name] ?? `YouTube işi: ${name}`;
}

/** How long a job has been running that had been for `seconds` at `receivedAt`. */
export function elapsedOf(seconds: number, receivedAt: number, now: number): string {
  return spanOf(Math.floor(seconds + Math.max(0, now - receivedAt) / 1000));
}
