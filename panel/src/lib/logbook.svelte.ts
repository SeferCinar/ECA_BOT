import { untrack } from "svelte";
import { get } from "./api";
import { live } from "./live.svelte";
import { fits, leftOver, merge, queryOf, type Filter } from "./log";
import { textOf } from "./toasts.svelte";
import type { LiveEvent, Stored } from "./types";

const PAGE = 100; // events that are asked for at a time
const REFILL = 200; // the same after a gap, as many as the server gives
const MOST = 1000; // stored events in the page
const MOST_LIVE = 100; // after so many new ones they are asked for as stored ones: less than REFILL
const LIVE_LIMIT = 500; // of those that the server does not store, because its disk is full

/** All that is in the log for this request. */
export async function askLog(query: URLSearchParams): Promise<Stored[]> {
  return (await get<{ events: Stored[] }>(live.path(`/events?${query}`))).events;
}

/** The log as the page shows it, for one filter: it starts with the newest events, gets older ones
 * page by page, and live ones as they come. There is one request at a time. */
export class Logbook {
  /** Whether the first page is there. */
  isLoaded = $state(false);
  /** Whether the server has older ones. */
  hasMore = $state(false);
  isBusy = $state(false);
  /** Why the page that was asked for last is not there. */
  failure = $state.raw<string | null>(null);

  #stored = $state.raw<Stored[]>([]); // the newest first
  #live = $state.raw<LiveEvent[]>([]); // the newest last
  /** The time of the row that was the first when somebody scrolled down. What is newer waits. */
  #anchor = $state<number | null>(null);

  readonly #all = $derived.by(() => {
    // One that is older than all of the pages will come with its own page.
    const oldest = this.hasMore ? (this.#stored.at(-1)?.ts ?? 0) : 0;
    return merge(
      this.#stored,
      this.#live.filter(({ ts }) => ts >= oldest),
    );
  });
  /** What the page shows, the newest first. */
  readonly entries = $derived.by(() => {
    const anchor = this.#anchor;
    return anchor === null ? this.#all : this.#all.filter(({ ts }) => ts <= anchor);
  });
  /** How many newer ones wait until somebody scrolls up. */
  readonly fresh = $derived(this.#all.length - this.entries.length);
  /** Older ones are not loaded any more, the page has enough. */
  readonly isFull = $derived(this.#stored.length >= MOST);

  // Not for the page: an $effect that calls one of the methods must not run again because of it.
  #filter: Filter | null = null;
  #about = "";
  #state: unknown;
  #heard: LiveEvent | undefined; // the last one that hear() has seen
  #unstored = 0; // live ones since the last request
  #hasGap = false; // there can be newer ones that did not come
  #number = 0; // of the filter: answers for another one are not wanted any more

  /** For an $effect. Another `state` means that events can have been missed. */
  open(filter: Filter, state: unknown): void {
    const about = `${live.guild} ${queryOf(filter)}`;
    untrack(() => {
      const isSame = about === this.#about;
      if (isSame && state === this.#state) return;
      this.#state = state;
      this.#hasGap = true;
      if (!isSame) {
        this.#about = about;
        this.#filter = filter;
        this.#begin();
      }
      if (!this.isBusy) void this.#refill();
    });
  }

  /** For an $effect: `events` are live.events, the newest last. */
  hear(events: LiveEvent[]): void {
    untrack(() => {
      const filter = this.#filter;
      if (!filter) return;
      const index = this.#heard ? events.lastIndexOf(this.#heard) : -1;
      if (this.#heard && index < 0 && events.length) this.#hasGap = true; // it was long ago
      const news = events.slice(index + 1).filter((event) => fits(event, filter));
      if (news.length) this.#live = [...this.#live, ...news].slice(-LIVE_LIMIT);
      if (this.#heard) this.#unstored += news.length; // else the first page has them too
      this.#heard = events.at(-1) ?? this.#heard;
      if (this.#unstored >= MOST_LIVE) this.#hasGap = true;
      this.#fillGap();
    });
  }

  /** Whether the top of the list is in sight: then new ones are shown at once. */
  follow(isAtTop: boolean): void {
    untrack(() => {
      if (!isAtTop) {
        this.#anchor ??= this.#all[0]?.ts ?? null;
        return;
      }
      if (this.#anchor === null) return;
      this.#anchor = null;
      this.#cut();
      this.#fillGap();
    });
  }

  /** Get the next page of older ones, if there is one. */
  older(): void {
    untrack(() => {
      const canAsk = this.isLoaded && !this.isBusy && this.failure === null;
      if (canAsk && this.hasMore && !this.isFull) void this.#addPage();
    });
  }

  /** For the button after a failure. */
  again(): void {
    this.failure = null;
    if (this.isLoaded) this.older();
    else void this.#refill();
  }

  #begin(): void {
    this.#number++;
    this.isLoaded = this.hasMore = this.isBusy = false;
    this.failure = this.#anchor = null;
    this.#stored = [];
    this.#live = [];
    this.#heard = undefined; // those of before can be missing in a server that cannot store
  }

  #fillGap(): void {
    if (this.#hasGap && this.isLoaded && !this.isBusy) void this.#refill();
  }

  /** The first page, also once more: it then has what was missed. */
  async #refill(): Promise<void> {
    const limit = this.isLoaded ? REFILL : PAGE;
    this.#hasGap = false;
    this.#unstored = 0;
    const page = await this.#ask({ limit });
    if (page === undefined) return;
    const isDone = page !== null && this.#join(page, limit);
    if (!isDone) this.#hasGap = true; // for the next event, or follow()
    this.isBusy = false; // not before the rows are there: the page then asks for more
    if (isDone) this.#fillGap(); // there can be another one by now
  }

  /** Bring the newest `page` together with what is there. Returns whether that could be done. */
  #join(page: Stored[], limit: number): boolean {
    const known = new Set(this.#stored.map(nameOf));
    const isJoined = page.some((event) => known.has(nameOf(event)));
    if (isJoined) {
      const added = new Set(page.map(nameOf));
      this.#stored = [...page, ...this.#stored.filter((event) => !added.has(nameOf(event)))];
    } else if (this.#anchor === null || !this.isLoaded) {
      // So much is missing that the old rows are far away, or the log has begun anew.
      this.#stored = page;
      this.hasMore = page.length === limit;
    } else {
      return false; // somebody reads the old rows
    }
    this.#live = leftOver(this.#stored, this.#live);
    this.isLoaded = true;
    if (this.#anchor === null) this.#cut();
    return true;
  }

  async #addPage(): Promise<void> {
    const page = await this.#ask({ limit: PAGE, before: this.#stored.at(-1)?.id });
    if (page === undefined) return;
    if (page) {
      this.#stored = [...this.#stored, ...page];
      this.hasMore = page.length === PAGE;
    }
    this.isBusy = false;
    this.#fillGap();
  }

  /** Null if it failed, undefined if nobody waits for the answer any more. */
  async #ask(which: { limit: number; before?: number }): Promise<Stored[] | null | undefined> {
    const number = this.#number;
    const query = queryOf(this.#filter!);
    for (const [name, value] of Object.entries(which)) query.set(name, `${value}`);
    this.isBusy = true;
    let page: Stored[] | null = null;
    let failure: string | null = null;
    try {
      page = await askLog(query);
    } catch (error) {
      failure = textOf(error);
    }
    if (number !== this.#number) return undefined;
    // While there are rows, a failure to get newer ones is that of the connection.
    if (!this.isLoaded || "before" in which) this.failure = failure;
    return page;
  }

  /** Let go of the oldest ones, they can be loaded again. */
  #cut(): void {
    if (this.#stored.length <= MOST) return;
    this.#stored = this.#stored.slice(0, MOST);
    this.hasMore = true;
  }
}

/** Ids alone are not enough: they start again at 1 once the log is empty. */
function nameOf({ id, ts }: Stored): string {
  return `${id} ${ts}`;
}

/** Outlives the page, so that going back leads to the same rows. */
export const logbook = new Logbook();
