import { needsClock, untilTomorrow } from "./clock";
import { live } from "./live.svelte";

const TICK = 250; // ms

let moment = $state(Date.now());
let isSeen = $state(true);
const today = $derived(new Date(moment + live.ahead).setHours(0, 0, 0, 0));

/** The only clock of the page. `now.moment` is Date.now(), and moves only while something needs it
 * (needsClock()) and somebody can see it, when the page is looked at again, and when a day begins.
 * Do not count its ticks: a tab that sleeps gets none. */
export const now = {
  get moment() {
    return moment;
  },
  /** The same by the clock of the bot: times that the bot tells are compared with this one. */
  get ofBot() {
    return moment + live.ahead;
  },
  /** The day it is for the bot, for dayOf() and whenOf(). It changes once a day only. */
  get today() {
    return today;
  },
};

/** For the App, once. */
export function runClock(): void {
  $effect(() => {
    const look = () => {
      isSeen = !document.hidden;
      if (isSeen) moment = Date.now(); // another day can have begun
    };
    look();
    document.addEventListener("visibilitychange", look);
    return () => document.removeEventListener("visibilitychange", look);
  });
  // What says "bugün" is wrong from then on.
  $effect(() => {
    void today;
    const timer = setTimeout(
      () => (moment = Date.now()),
      untilTomorrow(Date.now() + live.ahead) + TICK, // rather too late than too early
    );
    return () => clearTimeout(timer);
  });
  const isRunning = $derived(isSeen && needsClock(live.status, live.player, live.jobs));
  $effect(() => {
    if (!isRunning) return;
    moment = Date.now();
    const timer = setInterval(() => (moment = Date.now()), TICK);
    return () => clearInterval(timer);
  });
}
