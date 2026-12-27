// The lists of this server, and the one whose page is open.

import { untrack } from "svelte";
import { nameIn } from "./added";
import { get, send } from "./api";
import { live } from "./live.svelte";
import { withMove, type Move } from "./order";
import { Question } from "./question.svelte";
import { hrefOf, rename, route } from "./route.svelte";
import { fail, say } from "./toasts.svelte";
import type { LiveEvent, Playlist, PlaylistSongs, Track } from "./types";

const LONGEST_NAME = 60; // characters, MAX_NAME in eca_bot/core/playlists.py

export const lists = new Question<{ playlists: Playlist[] }>();
/** The open list with its songs. */
export const songs = new Question<PlaylistSongs>();

let place = ""; // the server and the step in the history for which the list was opened
let name = ""; // of the open list, by now
let seen: LiveEvent | undefined; // the last event that was looked at
let isGone = $state(false);

export const opened = {
  /** Whether somebody has deleted the list since it was opened. */
  get isGone() {
    return isGone;
  },
};

const placeNow = () => `${live.guild} ${route.entry}`;

// Both are for an $effect: they run again when something changed.

export function openLists(): void {
  lists.ask(live.guild, () => get(live.path("/playlists")), live.changes.playlists);
}

export function openList(wanted: string): void {
  const [now, state] = [placeNow(), live.changes.playlists];
  name = wanted;
  if (now !== place) {
    seen = untrack(() => live.events).at(-1);
    isGone = false;
  } else if (untrack(() => songs.answer)?.kind === "linked") {
    return; // nothing that changes here changes its songs, and YouTube is asked rarely
  }
  place = now;
  // With the name that it has when it is asked for, perhaps once more.
  const query = () => new URLSearchParams({ name });
  songs.ask(now, () => get(live.path(`/playlists/songs?${query()}`)), state);
}

/** For an $effect of the page: goes along with a new name, and notices that the list is deleted.
 * Also what happened while another page was open. */
export function watchList(): void {
  const { events } = live;
  if (placeNow() !== place) return; // another list is about to be opened
  const news = events.slice(seen ? events.indexOf(seen) + 1 : 0);
  seen = events.at(-1);
  for (const { kind, data } of news) {
    if (kind !== "playlist_changed") continue;
    // The address can have the name in another spelling than the server.
    const known = untrack(() => songs.answer)?.name ?? name;
    if (data.change === "delete" && data.playlist === known) isGone = true;
    if (data.change === "rename" && data.old_name === known) followTo(`${data.playlist}`);
  }
}

/** The open list is called otherwise now. */
export function followTo(newName: string): void {
  if (newName === name) return;
  name = newName;
  songs.amend((list) => ({ ...list, name: newName }));
  rename(hrefOf("playlist", { name: newName }));
}

/** Show a change of the open list, unless another one is open by now. */
function amend(where: string, change: (songs: Track[]) => Track[]): void {
  if (where === place) songs.amend((list) => ({ ...list, songs: change(list.songs) }));
}

// Each sends one request. The live state then has the page load the list again.

/** The ids are the keys of the songs. */
export async function moveSong(name: string, { id, before }: Move): Promise<boolean> {
  const where = place;
  try {
    await send(live.path("/playlists/move"), { name, key: id, before });
    amend(where, (songs) => withMove(songs.map(asEntry), { id, before }).map(({ track }) => track));
    return true;
  } catch (error) {
    fail(error);
    return false;
  }
}

export async function removeSong(name: string, { key, title }: Track): Promise<boolean> {
  const where = place;
  try {
    await send(live.path("/playlists/remove"), { name, key });
    amend(where, (songs) => songs.filter((song) => song.key !== key));
    say(`${nameIn(title)} listeden çıkarıldı.`);
    return true;
  } catch (error) {
    fail(error);
    return false;
  }
}

/** Put what a name or a link stands for at the end of a saved list. */
export async function addText(name: string, text: string): Promise<boolean> {
  try {
    const done = await send<{ title: string }>(live.path("/playlists/add"), { name, text });
    say(`${nameIn(done.title)} listeye eklendi.`);
    return true;
  } catch (error) {
    fail(error);
    return false;
  }
}

/** A song of a saved list, which has each only once, for lib/order.ts. */
export function asEntry(track: Track): { id: string; track: Track } {
  return { id: track.key, track };
}

export function copyNameOf(name: string): string {
  const end = " kopyası";
  return `${cutName(name, LONGEST_NAME - end.length)}${end}`;
}

/** `name` as long as a list can be called. */
export function cutName(name: string, most = LONGEST_NAME): string {
  return [...name].slice(0, most).join("").trim();
}
