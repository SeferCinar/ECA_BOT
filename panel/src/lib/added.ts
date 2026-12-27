// What to say when songs were added. The bot answers with the facts, not with a text.

import { escaped } from "./markup";
import { shorten } from "./shorten";

/** The answer of /play, /queue and /playlists/play. */
export interface Added {
  count: number;
  /** Of the list, or else of the song. */
  title: string;
  /** Of the first song in the queue, from 1. 0: it is the current one. */
  position: number;
  /** Whether the bot is in a voice channel. */
  connected: boolean;
  paused: boolean;
  /** Why the bot could not come. The songs are queued all the same. */
  voice_error?: string;
  /** Only of a list of this server: songs left out because their files are gone. */
  missing?: number;
  /** Likewise: it has more songs than are taken. */
  cut?: boolean;
}

/** The answer of /playlists/import. */
export interface Imported {
  name: string;
  count: number;
  /** Songs that the list had already. */
  repeated: number;
  /** There were more songs than fit. */
  cut: boolean;
}

const LONGEST = 100; // characters of a title

/** A title or the name of a list inside a text for say(). */
export function nameIn(title: string): string {
  const short = shorten(title, (text) => text.length <= LONGEST);
  // Between signs that keep its direction of writing to itself.
  return `**\u2068${escaped(short)}\u2069**`;
}

export function addedText(added: Added, isList = false): string {
  const { count, title, position, connected, paused } = added;
  let text: string;
  if (isList) {
    text = `${title ? `${nameIn(title)} listesinden` : "Listeden"} ${count} şarkı kuyruğa eklendi.`;
    if (added.missing) text += ` ${added.missing} şarkının dosyası artık yok, atlandı.`;
    if (added.cut) text += " Liste daha uzun, gerisi alınmadı.";
  } else {
    // Of a link that was not looked up yet only the address is known.
    const name = /^https?:\/\//.test(title) ? "Şarkı" : nameIn(title);
    if (position) text = `${name} kuyruğa eklendi, ${position}. sırada.`;
    else text = connected ? `${name} birazdan çalıyor.` : `${name} kuyruğa eklendi.`;
  }
  return paused ? `${text} Müzik duraklatılmış.` : text;
}

export function importedText({ name, count, repeated, cut }: Imported): string {
  let text = `${nameIn(name)} listesine ${count} şarkı aktarıldı`;
  if (repeated) text += `, ${repeated} şarkı zaten listedeydi`;
  return cut ? `${text}. Kaynak daha uzun, hepsi sığmadı.` : `${text}.`;
}
