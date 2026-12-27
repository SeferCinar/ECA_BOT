import { live } from "./live.svelte";
import { route } from "./route.svelte";
import type { Collection, Track } from "./types";

// What the panel asks in a dialog of its own, whatever page is open: see parts/Asks.svelte. The
// row that led there can be gone meanwhile. Each question is an object of its own: an answer that
// comes late ends only the one that it belongs to, see end().

export interface AskList {
  track: Track;
}

export interface AskName {
  list: Collection;
  way: "link" | "import";
}

export interface AskVoice {
  /** Why the bot could not come by itself, or "". */
  why: string;
}

class Asks {
  /** Into which saved list the song goes. */
  list = $state.raw<AskList | null>(null);
  /** Under which name a list of YouTube is kept. */
  name = $state.raw<AskName | null>(null);
  /** Into which voice channel the bot goes. */
  voice = $state.raw<AskVoice | null>(null);

  /** Close the dialog of this question, if it is still open. */
  end(ask: AskList | AskName | AskVoice): void {
    if (this.list === ask) this.list = null;
    if (this.name === ask) this.name = null;
    if (this.voice === ask) this.voice = null;
  }

  clear(): void {
    this.list = this.name = this.voice = null;
  }

  // Not for the page, like what Question remembers.
  #place = "";

  /** Tell which place of the panel is open. Another page, list or server ends all questions:
   * they were about what was there before. */
  arrive(): void {
    const place = `${live.guild} ${route.entry}`;
    if (place !== this.#place) this.clear();
    this.#place = place;
  }
}

export const asks = new Asks();
