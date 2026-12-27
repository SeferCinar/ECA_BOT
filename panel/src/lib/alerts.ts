// What is wrong right now, for the strip at the top of every page.

import { hrefOf } from "./route.svelte";
import type { Live } from "./live.svelte";

export interface Alert {
  id: string;
  title: string;
  /** What it means, in the words of the panel. */
  text: string;
  /** The same in the words of the bot, which can be long. */
  details?: string;
  /** Since when, in milliseconds by the clock of the bot. */
  since?: number;
  /** A button that loads the page again. */
  reload?: string;
  link?: { label: string; href: string };
}

type Known = Pick<Live, "status" | "outdated" | "guild" | "discord" | "health">;

/** The most important first. Each stays until what it tells of is over. */
export function alertsOf({ status, outdated, guild, discord, health }: Known): Alert[] {
  // Without a connection nobody knows how the rest is by now.
  if (status === "expired") {
    const text = "Yeniden giriş yapmak için sayfayı yenile.";
    return [{ id: status, title: "Oturum doldu", text, reload: "Sayfayı yenile" }];
  }
  if (status === "lost") {
    return [{ id: status, title: "Bota ulaşılamıyor", text: "Yeniden deneniyor." }];
  }
  const found: Alert[] = [];
  if (guild !== "0" && discord === false) {
    const text = "Bot yeniden bağlanmayı deniyor.";
    found.push({ id: "discord", title: "Discord bağlantısı koptu", text });
  }
  // Null stands for "all is well" as well as for "not known yet".
  if (health?.problem) {
    found.push({
      id: "youtube",
      title: "YouTube sorunu",
      text: health.text ? "" : "Bazı şarkılar açılmayabilir.",
      ...(health.text && { details: health.text }),
      ...(health.since && { since: health.since * 1000 }),
      link: { label: "Çerez yükle", href: hrefOf("settings", { section: "cookies" }) },
    });
  }
  if (outdated) {
    const text = "Bot güncellendi.";
    found.push({ id: "outdated", title: "Panelin yeni sürümü var", text, reload: "Yeni sürümü aç" });
  }
  return found;
}
