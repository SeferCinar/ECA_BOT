// What can be done with a song wherever it is shown. Each function sends one request, says what
// came of it, and returns whether it worked.

import type { MenuEntry } from "../parts/Menu.svelte";
import { addedText, nameIn, type Added } from "./added";
import { send } from "./api";
import { asks } from "./asks.svelte";
import { live } from "./live.svelte";
import { marks, setBlocked, setFavorite } from "./marks.svelte";
import { fail, say } from "./toasts.svelte";
import type { Item, Track } from "./types";

/** Queue a song that the panel was shown. */
export function addSong(track: Track): Promise<boolean> {
  return add("/queue", { key: track.key }, false);
}

/** Queue what a link leads to. */
export function addLink(link: string, isList = false): Promise<boolean> {
  return add("/play", { text: link }, isList);
}

/** Queue a list of this server. */
export function playList(name: string): Promise<boolean> {
  return add("/playlists/play", { name }, true);
}

/** Queue the favorites of all. */
export function playFavorites(): Promise<boolean> {
  return add("/favorites/play", {}, true);
}

async function add(path: string, body: object, isList: boolean): Promise<boolean> {
  const { guild } = live;
  try {
    const added = await send<Added>(live.path(path), body);
    say(addedText(added, isList));
    // Nothing will be heard before the bot is in a channel, and it does not know in which.
    if (!added.connected && guild === live.guild) asks.voice = { why: added.voice_error ?? "" };
    return true;
  } catch (error) {
    fail(error);
    return false;
  }
}

/** Save the current or a waiting song in the music folder. How it ends, the live state tells. */
export async function saveSong(item: Item): Promise<boolean> {
  try {
    await send(live.path("/save"), { item_id: item.id });
    say(`${nameIn(item.track.title)} MP3 olarak kaydediliyor.`);
    return true;
  } catch (error) {
    fail(error);
    return false;
  }
}

/** For the menu of a song. `item`: it is the current one, or waits. */
export function songEntries(track: Track, item?: Item): MenuEntry[] {
  const [isFavorite, isBlocked] = [marks.isFavorite(track), marks.isBlocked(track)];
  const entries = [
    { label: "Kuyruğa ekle", onselect: () => void addSong(track) },
    { label: "Listeye ekle", onselect: () => void (asks.list = { track }) },
    {
      label: isFavorite ? "Favorilerden çıkar" : "Favorilere ekle",
      onselect: () => void setFavorite(track, !isFavorite),
    },
    {
      label: isBlocked ? "Autoplay'de yine çalsın" : "Autoplay'de çalma",
      onselect: () => void setBlocked(track, !isBlocked),
    },
  ];
  if (item) entries.push({ label: "MP3 kaydet", onselect: () => void saveSong(item) });
  return entries;
}
