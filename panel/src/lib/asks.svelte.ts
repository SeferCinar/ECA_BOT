import type { Track } from "./types";

// What the panel asks in a dialog of its own, whatever page is open: see parts/Asks.svelte. The
// row that led there can be gone meanwhile.

let song = $state.raw<Track | null>(null);
let voice = $state.raw<{ why: string } | null>(null);

export const asks = {
  /** The song for which a list is to be chosen. */
  get song() {
    return song;
  },
  set song(track: Track | null) {
    song = track;
  },
  /** Set when a voice channel is to be chosen, with a text of the bot, or "". */
  get voice() {
    return voice;
  },
  set voice(ask: { why: string } | null) {
    voice = ask;
  },
};
