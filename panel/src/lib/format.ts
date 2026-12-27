const DAY = new Intl.DateTimeFormat("tr", { day: "numeric", month: "short" });
const DATE = new Intl.DateTimeFormat("tr", { day: "numeric", month: "short", year: "numeric" });
const TIME = new Intl.DateTimeFormat("tr", { hour: "2-digit", minute: "2-digit", hour12: false });

/** 90 -> "1:30", 3723 -> "1:02:03", like the bot writes it. */
export function lengthOf(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  const two = (number: number) => String(number).padStart(2, "0");
  const minutes = Math.floor(whole / 60);
  if (minutes < 60) return `${minutes}:${two(whole % 60)}`;
  return `${Math.floor(minutes / 60)}:${two(minutes % 60)}:${two(whole % 60)}`;
}

/** Who added a song. The history knows autoplay only by its name, REQUESTER in
 * eca_bot/player/autoplay.py. */
export function addedBy(requester: string, isAutoplay = requester === "Autoplay"): string {
  return isAutoplay ? "autoplay" : `ekleyen ${requester}`;
}

/** The time of day, "22:43", where this browser is. `moment` is Date.now(). */
export function timeOf(moment: number): string {
  return TIME.format(moment);
}

/** Day and time, "dün 22:43" or "25 Ara 22:43", where this browser is. */
export function whenOf(moment: number, now = Date.now()): string {
  const [then, today] = [new Date(moment), new Date(now)];
  const yesterday = new Date(now);
  yesterday.setDate(today.getDate() - 1);
  let day = (then.getFullYear() === today.getFullYear() ? DAY : DATE).format(then);
  if (then.toDateString() === today.toDateString()) day = "bugün";
  if (then.toDateString() === yesterday.toDateString()) day = "dün";
  return `${day} ${timeOf(moment)}`;
}
