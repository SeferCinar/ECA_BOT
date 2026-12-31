// What the bot does right now. It tells that over one WebSocket for as long as the page is open.

import { get, onExpired, SessionExpired } from "./api";
import type * as Types from "./types";

type Timer = ReturnType<typeof setTimeout>;

const PAUSES = [1, 2, 5, 10]; // seconds before each new try, the last one again and again
const PROVEN = 10; // seconds after which a connection counts as a good one
const PATIENCE = 10; // seconds for the first word of the server
const SILENCE = 30; // seconds; while a song plays the server says something every 10
const SLEPT = 60; // seconds without a word after which a page that is looked at again asks anew
const MAX_EVENTS = 500;
const NO_GUILD = "0"; // the server knows it as "none"
const CHOICE = "guild"; // in the session storage

export class Live {
  /** "lost": it is trying again. "expired": only loading the page again helps. */
  status = $state<"connecting" | "open" | "lost" | "expired">("connecting");
  /** The server has another version of the panel than this one. */
  outdated = $state(false);
  /** Milliseconds by which the clock of the bot is ahead of the one of this device, which can be
   * wrong. For now.ofBot and now.today in now.svelte.ts. */
  ahead = $state(0);
  /** Null until the bot has answered for the first time. */
  boot = $state.raw<Types.Bootstrap | null>(null);
  /** The guild that is shown, "0" if there is none. */
  guild = $state(NO_GUILD);

  // Each is null until the server has sent it.
  player = $state.raw<Types.PlayerView | null>(null);
  /** When `player` came, for lib/clock.ts. */
  receivedAt = $state(0);
  queue = $state.raw<Types.Item[] | null>(null);
  jobs = $state.raw<Types.Jobs | null>(null);
  /** When `jobs` came, for elapsedOf(). */
  jobsAt = $state(0);
  health = $state.raw<Types.Health | null>(null);
  voice = $state.raw<Types.Voice | null>(null);

  /** What happened while the page was open, the newest last. */
  events = $state.raw<Types.LiveEvent[]>([]);
  /** Go up when something changed, or may have: a page that reads its counter in an $effect can
   * load its content there again. */
  changes = $state<Record<Types.Change, number>>({
    playlists: 0,
    settings: 0,
    library: 0,
    favorites: 0,
    blocks: 0,
    events: 0,
  });

  #build = ""; // that of this page
  #socket: WebSocket | null = null;
  #retry: Timer | undefined;
  #limit: Timer | undefined; // for the next word of the server
  #tries = 0; // to connect
  #again: Timer | undefined; // for another try to ask, while the connection is good
  #failures = 0; // of asking
  #hasGap = false; // something can have changed that the open page was not told
  #openedAt = 0; // 0: there was no word yet
  #heardAt = 0;
  #asked = 0;
  #listeners = new AbortController();

  /** Whether Discord is reached, null if unknown. The live state knows it better than an answer,
   * which can be older. */
  get discord(): boolean | null {
    return this.voice?.connected ?? this.boot?.connected ?? null;
  }

  /** The address of something of the guild, for get() and send(). */
  path(path: string): string {
    return `/guilds/${this.guild}${path}`;
  }

  start(): void {
    const { signal } = this.#listeners;
    onExpired(() => this.#expire());
    window.addEventListener("online", () => this.#wake(), { signal });
    document.addEventListener("visibilitychange", () => this.#wake(), { signal });
    void this.#begin();
  }

  stop(): void {
    this.#listeners.abort();
    this.#asked++;
    clearTimeout(this.#retry);
    this.#drop();
  }

  /** Show another guild. */
  choose(guild: string): void {
    if (guild === this.guild) return;
    try {
      sessionStorage.setItem(CHOICE, guild);
    } catch {
      // Not allowed in this browser: it is forgotten with the page.
    }
    this.#show(guild);
    if (this.#socket) this.#connect();
    else this.#hasGap = true; // what the page asks for now will fail
  }

  // --- The connection ---

  /** Ask first: only an answer, and not a closed WebSocket, tells that the session expired. */
  async #begin(): Promise<void> {
    this.#retry = undefined;
    if (await this.#bootstrap()) this.#connect();
  }

  /** Connect, also instead of a connection that is there. */
  #connect(): void {
    this.#drop();
    const scheme = location.protocol === "https:" ? "wss:" : "ws:";
    const address = `${scheme}//${location.host}/api/live?guild=${this.guild}`;
    const socket = (this.#socket = new WebSocket(address));
    socket.onmessage = ({ data }) => this.#hear(JSON.parse(data));
    socket.onclose = () => this.#lose();
    this.#openedAt = 0;
    this.#expectWord(PATIENCE, () => this.#lose());
  }

  /** Instead of a connection that seems to be dead. */
  #reconnect(): void {
    this.#hasGap = true;
    this.#connect();
  }

  #drop(): void {
    clearTimeout(this.#limit);
    clearTimeout(this.#again);
    if (!this.#socket) return;
    this.#socket.onmessage = this.#socket.onclose = null;
    this.#socket.close();
    this.#socket = null;
  }

  #lose(): void {
    if (this.#openedAt && Date.now() - this.#openedAt > PROVEN * 1000) this.#tries = 0;
    this.#openedAt = 0;
    this.#drop();
    this.#hasGap = true;
    this.status = "lost";
    clearTimeout(this.#retry);
    this.#retry = setTimeout(() => void this.#begin(), pauseAfter(this.#tries++));
  }

  #expire(): void {
    this.status = "expired";
    this.#asked++;
    clearTimeout(this.#retry);
    this.#retry = undefined;
    this.#drop();
  }

  /** The page is looked at again, or the network is back. A connection can have died unnoticed
   * meanwhile, and a pause need not be waited for. */
  #wake(): void {
    if (document.hidden) return;
    if (this.#retry !== undefined) {
      clearTimeout(this.#retry);
      void this.#begin();
    } else if (this.#socket && Date.now() - this.#heardAt > SLEPT * 1000) {
      this.#reconnect();
    }
  }

  #expectWord(seconds: number, otherwise: () => void): void {
    clearTimeout(this.#limit);
    this.#limit = setTimeout(otherwise, seconds * 1000);
  }

  // --- What comes ---

  #hear(message: Types.Message): void {
    this.#heardAt = Date.now();
    switch (message.type) {
      case "hello":
        this.ahead = message.now * 1000 - this.#heardAt;
        this.#greet(message.build);
        break;
      case "player":
        this.player = message;
        this.receivedAt = this.#heardAt;
        break;
      case "queue":
        this.queue = message.items;
        break;
      case "jobs":
        this.jobs = message;
        this.jobsAt = this.#heardAt;
        break;
      case "health":
        this.health = message;
        break;
      case "voice":
        this.voice = message;
        break;
      case "event":
        this.events = [...this.events.slice(1 - MAX_EVENTS), message];
        break;
      case "changed":
        if (message.what === "guilds") void this.#bootstrap();
        else this.changes[message.what]++;
        break;
    }
    clearTimeout(this.#limit);
    if (this.player?.state === "playing") this.#expectWord(SILENCE, () => this.#reconnect());
  }

  #greet(build: string): void {
    this.status = "open";
    this.#openedAt = this.#heardAt;
    this.#compare(build);
    if (this.#hasGap) {
      for (const what of Object.keys(this.changes)) this.changes[what as Types.Change]++;
    }
    this.#hasGap = false;
    // The guilds can have changed between the last answer and this connection.
    void this.#bootstrap();
  }

  /** Whether its answer is the latest. Failures are dealt with here. */
  async #bootstrap(): Promise<boolean> {
    clearTimeout(this.#again);
    const number = ++this.#asked;
    let boot: Types.Bootstrap;
    try {
      boot = await get<Types.Bootstrap>("/bootstrap", PATIENCE);
    } catch (error) {
      if (number === this.#asked && !(error instanceof SessionExpired)) this.#failToAsk();
      return false;
    }
    if (number !== this.#asked) return false;
    this.#failures = 0;
    this.boot = boot;
    this.#compare(boot.build);
    const guild = choiceOf(boot.guilds, this.guild);
    if (guild !== this.guild) {
      this.#show(guild);
      if (this.#socket) this.#connect();
    }
    return true;
  }

  #failToAsk(): void {
    if (this.#socket) {
      // The live state still comes, so nothing is wrong that anybody has to know.
      this.#again = setTimeout(() => void this.#bootstrap(), pauseAfter(this.#failures++));
    } else if (this.#retry === undefined) {
      this.#lose();
    } // else the connection was lost meanwhile, and the next try is planned already
  }

  #compare(build: string): void {
    this.#build ||= build;
    this.outdated = build !== this.#build;
  }

  /** Forget what is about the guild that was shown until now. Its page is made anew. */
  #show(guild: string): void {
    this.guild = guild;
    this.#hasGap = false;
    this.player = this.queue = this.voice = null;
    this.events = [];
    this.changes.events++; // what was asked before does not have what happens until the next time
  }
}

/** Milliseconds to wait after so many failures before this one. */
function pauseAfter(failures: number): number {
  return PAUSES[Math.min(failures, PAUSES.length - 1)]! * 1000;
}

/** The guild that is shown already, the one that was chosen before, or the first one. */
function choiceOf(guilds: Types.Guild[], shown: string): string {
  let chosen: string | null = null;
  try {
    chosen = sessionStorage.getItem(CHOICE);
  } catch {
    // As in choose().
  }
  const known = [shown, chosen].find((id) => guilds.some((guild) => guild.id === id));
  return known ?? guilds[0]?.id ?? NO_GUILD;
}

export const live = new Live();
