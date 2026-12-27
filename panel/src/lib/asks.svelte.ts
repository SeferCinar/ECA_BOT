import { live } from "./live.svelte";
import { route } from "./route.svelte";
import type { Collection, LiveEvent, Track } from "./types";

// What the panel asks in a dialog of its own, whatever page is open: see parts/Asks.svelte. The
// row that led there can be gone meanwhile. Each question is an object of its own: an answer that
// comes late ends only the one that it belongs to, see end().

export interface AskList {
  track: Track;
}

export interface AskName {
  list: Pick<Collection, "title" | "link">;
  /** "copy": of a linked list of this server. */
  way: "link" | "import" | "copy";
}

export interface AskVoice {
  /** Why the bot could not come by itself, or "". */
  why: string;
}

/** About the list whose page is open. Its name can change while the question is. */
export interface AskRename {
  readonly name: string;
}

export interface AskDrop extends AskRename {
  /** What goes away with it. */
  details: string;
}

/** What happened to one song. */
export interface AskSteps {
  /** Ties its events together, null if there is only `event`. */
  op: string | null;
  /** The one that was clicked. */
  event?: LiveEvent;
}

class Asks {
  /** Into which saved list the song goes. */
  list = $state.raw<AskList | null>(null);
  /** Under which name a list of YouTube is kept. */
  name = $state.raw<AskName | null>(null);
  /** Into which voice channel the bot goes. */
  voice = $state.raw<AskVoice | null>(null);
  /** How a new list is called. */
  create = $state.raw<object | null>(null);
  /** Which list of YouTube is wanted, and under which name. */
  source = $state.raw<object | null>(null);
  /** How the list is called from now on. */
  rename = $state.raw<AskRename | null>(null);
  /** Whether the list may be deleted. */
  drop = $state.raw<AskDrop | null>(null);
  /** Not a question: which song's steps are shown. */
  steps = $state.raw<AskSteps | null>(null);

  /** Close the dialog of this question, if it is still open. */
  end(ask: object): void {
    if (this.list === ask) this.list = null;
    if (this.name === ask) this.name = null;
    if (this.voice === ask) this.voice = null;
    if (this.create === ask) this.create = null;
    if (this.source === ask) this.source = null;
    if (this.rename === ask) this.rename = null;
    if (this.drop === ask) this.drop = null;
    if (this.steps === ask) this.steps = null;
  }

  clear(): void {
    this.voice = null;
    this.#clearPage();
  }

  #clearPage(): void {
    this.list = this.name = null;
    this.create = this.source = this.rename = this.drop = this.steps = null;
  }

  // Not for the page, like what Question remembers.
  #guild = "";
  #entry = 0;

  /** Tell which place of the panel is open. Another server ends all questions, another page or
   * list those that were about what was there before. The bot needs its channel on every page. */
  arrive(): void {
    const { guild } = live;
    const { entry } = route;
    if (guild !== this.#guild) this.clear();
    else if (entry !== this.#entry) this.#clearPage();
    this.#guild = guild;
    this.#entry = entry;
  }
}

export const asks = new Asks();
