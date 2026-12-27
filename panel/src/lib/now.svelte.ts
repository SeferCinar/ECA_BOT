import { needsClock } from "./clock";
import { live } from "./live.svelte";

const TICK = 250; // ms

let moment = $state(Date.now());
let isSeen = $state(true);

/** The only clock of the page. `now.moment` is Date.now(), and moves only while something needs it
 * (needsClock()) and somebody can see it, and when the page is looked at again. Do not count its
 * ticks: a tab that sleeps gets none. */
export const now = {
  get moment() {
    return moment;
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
  const isRunning = $derived(isSeen && needsClock(live.status, live.player, live.jobs));
  $effect(() => {
    if (!isRunning) return;
    moment = Date.now();
    const timer = setInterval(() => (moment = Date.now()), TICK);
    return () => clearInterval(timer);
  });
}
