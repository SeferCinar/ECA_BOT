const DAY = new Intl.DateTimeFormat("tr", { day: "numeric", month: "short" });
const DATE = new Intl.DateTimeFormat("tr", { day: "numeric", month: "short", year: "numeric" });
const CLOCK = new Intl.DateTimeFormat("tr", { timeStyle: "medium", hour12: false });
const NUMBER = new Intl.NumberFormat("tr", { maximumFractionDigits: 1 });
const TIME = new Intl.DateTimeFormat("tr", { hour: "2-digit", minute: "2-digit", hour12: false });

/** 90 -> "1:30", 3723 -> "1:02:03", like the bot writes it. */
export function lengthOf(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  const two = (number: number) => String(number).padStart(2, "0");
  const minutes = Math.floor(whole / 60);
  if (minutes < 60) return `${minutes}:${two(whole % 60)}`;
  return `${Math.floor(minutes / 60)}:${two(minutes % 60)}:${two(whole % 60)}`;
}

/** The same in words, for screen readers: 90 -> "1 dakika 30 saniye". */
export function lengthSaid(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  const parts = [
    [Math.floor(whole / 3600), "saat"],
    [Math.floor(whole / 60) % 60, "dakika"],
    [whole % 60, "saniye"],
  ] as const;
  const said = parts.filter(([count]) => count).map(([count, unit]) => `${count} ${unit}`);
  return said.join(" ") || "0 saniye";
}

/** Who added a song, null if it was autoplay. The history knows that only by its name, REQUESTER
 * in eca_bot/player/autoplay.py. */
export function personOf(requester: string, isAutoplay = requester === "Autoplay"): string | null {
  return isAutoplay ? null : requester;
}

/** Of the window. The page comes first: screen readers begin with it. */
export function titleOf(page: string, song: string | undefined): string {
  return [page, song, "ECA-BOT"].filter(Boolean).join(" - ");
}

/** The time of day, "22:43", where this browser is. `moment` is Date.now(). */
export function timeOf(moment: number): string {
  return TIME.format(moment);
}

/** The time of day to the second, "22:43:05", where this browser is. */
export function clockOf(moment: number): string {
  return CLOCK.format(moment);
}

/** How long something took: "0,8 sn", "12 sn", "1 dk 5 sn", "1 sa 2 dk". */
export function spanOf(seconds: number): string {
  const tenths = Math.max(0, Math.round(seconds * 10) / 10);
  if (tenths < 10) return `${NUMBER.format(tenths)} sn`;
  const whole = Math.round(tenths);
  if (whole < 60) return `${whole} sn`;
  const [large, small, units] =
    whole < 3600
      ? [Math.floor(whole / 60), whole % 60, ["dk", "sn"]]
      : [Math.floor(whole / 3600), Math.floor((whole % 3600) / 60), ["sa", "dk"]];
  return `${large} ${units[0]}${small ? ` ${small} ${units[1]}` : ""}`;
}

/** The size of a file: "812 B", "2,1 KB", "1 MB". */
export function sizeOf(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${NUMBER.format(bytes / 1024)} KB`;
  return `${NUMBER.format(bytes / 1024 ** 2)} MB`;
}

/** How long two songs overlap. */
export function fadeOf(seconds: number): string {
  return seconds ? `${seconds} sn` : "kapalı";
}

/** The same for screen readers. */
export function fadeSaid(seconds: number): string {
  return seconds ? `${seconds} saniye` : "kapalı";
}

/** "bugün", "dün" or "25 Ara", where this browser is. `now` is now.today for a time that the bot
 * tells. */
export function dayOf(moment: number, now: number): string {
  const [then, today, yesterday] = [new Date(moment), new Date(now), new Date(now)];
  yesterday.setDate(today.getDate() - 1);
  if (then.toDateString() === today.toDateString()) return "bugün";
  if (then.toDateString() === yesterday.toDateString()) return "dün";
  return (then.getFullYear() === today.getFullYear() ? DAY : DATE).format(then);
}

/** Day and time, "dün 22:43" or "25 Ara 22:43", as dayOf(). */
export function whenOf(moment: number, now: number): string {
  return `${dayOf(moment, now)} ${timeOf(moment)}`;
}
