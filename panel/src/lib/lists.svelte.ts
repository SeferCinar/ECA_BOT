// The lists of this server, and the one whose page is open.

import { untrack } from "svelte";
import { nameIn } from "./added";
import { get, send } from "./api";
import { asks } from "./asks.svelte";
import { live } from "./live.svelte";
import { withMove, type Move } from "./order";
import { Question } from "./question.svelte";
import { go, hrefOf, rename, route } from "./route.svelte";
import { fail, say } from "./toasts.svelte";
import type { LiveEvent, Playlist, PlaylistSongs, Track } from "./types";

const LONGEST_NAME = 60; // characters, MAX_NAME in eca_bot/core/playlists.py

export const lists = new Question<{ playlists: Playlist[] }>();
/** The open list with its songs. */
export const songs = new Question<PlaylistSongs>();

/** A list that was made here: the news of that is none for its page. */
interface Made {
  place: string;
  change: string;
  name: string;
  /** The last event before it was asked for. */
  since: LiveEvent | undefined;
  /** The state of live.changes.events then: another one means that events can be missing. */
  connection: number;
}

let guild = ""; // whose lists were asked for
let heard: LiveEvent | undefined; // the last event before they were asked for
let place = ""; // the server and the step in the history for which the list was opened
let name = ""; // of the open list, by now
let about = ""; // the same, and another one after the list was made again
let loaded = 0; // the state of live.changes for which its songs were asked for
let seen: LiveEvent | undefined; // the last event that was looked at
let made: Made | null = null;
let gone = $state<string | null>(null); // the name of the open list, once it is deleted

export const opened = {
  /** The last name that is known of the open list. */
  get name() {
    return songs.answer?.name ?? route.query.get("name") ?? name;
  },
  /** Whether somebody has deleted the list since it was opened. */
  get isGone() {
    return gone !== null;
  },
};

const placeNow = () => `${live.guild} ${route.entry}`;

/** What the page of all lists has about this one. */
export function knownList(name: string): Playlist | undefined {
  const { answer } = lists;
  return guild === live.guild ? answer?.playlists.find((list) => list.name === name) : undefined;
}

// These are for an $effect: they run again when something changed.

export function openLists(): void {
  guild = live.guild;
  const fetch = () => {
    heard = live.events.at(-1);
    return get<{ playlists: Playlist[] }>(live.path("/playlists"));
  };
  lists.ask(guild, fetch, live.changes.playlists);
}

/** YouTube is asked rarely. So the songs are only loaded again if the list is known to be a saved
 * one, or if it was deleted and all lists have one with its name again. The first answer is waited
 * for in any case. */
export function openList(wanted: string): void {
  const [now, state] = [placeNow(), live.changes.playlists];
  const kind = songs.answer?.kind ?? knownList(wanted)?.kind;
  name = wanted;
  if (now !== place) {
    place = about = now;
    seen = untrack(() => live.events).at(-1);
    gone = null;
  } else if (gone !== null) {
    if (!knownList(gone)) return;
    gone = null;
    about = `${now} ${state}`; // it is another list, so nothing of the old one stays
  } else {
    if (state === loaded || kind !== "saved" || songs.isOpen) return;
    if (isOwnNews() && songs.failure === null) {
      loaded = state;
      return;
    }
  }
  loaded = state;
  songs.ask(about, fetchSongs, state);
}

/** For the button after a failure. */
export function openAgain(): void {
  loaded = live.changes.playlists;
  songs.again();
}

async function fetchSongs(): Promise<PlaylistSongs> {
  const asked = name;
  const query = new URLSearchParams({ name });
  const list = await get<PlaylistSongs>(live.path(`/playlists/songs?${query}`));
  return asked === name ? list : { ...list, name }; // it was renamed meanwhile
}

/** Call it before a list is made. What it gives opens the page of the list once it is there. */
export function making(change: "create" | "import"): (name: string) => void {
  const since = live.events.at(-1);
  const { playlists: state, events: connection } = live.changes;
  return (name) => {
    go(hrefOf("playlist", { name }));
    // Else the page is told already, and will not be once more.
    if (live.changes.playlists !== state) return;
    made = { place: placeNow(), change, name, since, connection };
  };
}

/** Whether all that has changed is that the open list was made here. Its page has been loaded
 * after that. */
function isOwnNews(): boolean {
  const [own, events] = [made, untrack(() => live.events)];
  made = null;
  if (own?.place !== place) return false;
  if (own.connection !== untrack(() => live.changes.events)) return false;
  const [first, ...others] = after(own.since, events);
  const isOwn = first?.data.change === own.change && first.data.playlist === own.name;
  return isOwn && !others.length;
}

/** The changes of lists that came after the event `last`. */
function after(last: LiveEvent | undefined, events: LiveEvent[]): LiveEvent[] {
  const news = events.slice(last ? events.indexOf(last) + 1 : 0);
  return news.filter((event) => event.kind === "playlist_changed");
}

/** Goes along with a new name, and notices that the list is deleted. Also what happened while
 * another page was open. */
export function watchList(): void {
  const { events } = live;
  if (placeNow() !== place) return; // another list is about to be opened
  const news = after(seen, events);
  seen = events.at(-1);
  for (const event of news) {
    const { data } = event;
    // The address can have the name in another spelling than the server.
    const known = untrack(() => songs.answer)?.name ?? name;
    if (data.change === "delete" && data.playlist === known) {
      gone = known;
      // If they are newer than that, a list of this name is another one: openList() shows it.
      const isOld = !heard || events.indexOf(heard) < events.indexOf(event);
      if (isOld) amendLists((all) => all.filter((list) => list.name !== known));
    }
    if (data.change === "rename" && data.old_name === known) followTo(`${data.playlist}`);
  }
}

/** When the list is gone nothing is left to ask about it. */
export function endQuestions(): void {
  const isLost = songs.failure !== null && !knownList(opened.name);
  if (gone !== null || isLost) asks.rename = asks.drop = null;
}

/** The open list is called otherwise now. */
export function followTo(newName: string): void {
  if (newName === name) return;
  const old = opened.name;
  name = newName;
  amendLists((all) => all.map((list) => (list.name === old ? { ...list, name: newName } : list)));
  songs.amend((list) => ({ ...list, name: newName }), true);
  rename(hrefOf("playlist", { name: newName }));
}

/** Show a change of the open list among all of them, before they are loaded again. */
function amendLists(change: (all: Playlist[]) => Playlist[]): void {
  if (guild === live.guild) lists.amend(({ playlists }) => ({ playlists: change(playlists) }));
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
