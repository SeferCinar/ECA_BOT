// What follows from the answers in the dialogs of parts/Asks.svelte. Each function sends one
// request about what was asked, whatever is open by now, and ends its own question if it worked.

import { importedText, nameIn, type Imported } from "./added";
import { send } from "./api";
import {
  asks,
  type AskDrop,
  type AskList,
  type AskName,
  type AskRename,
  type AskVoice,
} from "./asks.svelte";
import { followTo, making } from "./lists.svelte";
import { live } from "./live.svelte";
import { go, hrefOf, route } from "./route.svelte";
import { fail, say } from "./toasts.svelte";
import type { VoiceChannel } from "./types";

/** Put the song into a saved list. `create`: into a new one, which must not be there yet. */
export async function addToList(ask: AskList, name: string, create: boolean): Promise<boolean> {
  try {
    const body = { name, key: ask.track.key, create };
    const done = await send<{ name: string; title: string }>(live.path("/playlists/add"), body);
    say(`${nameIn(done.title)}, ${nameIn(done.name)} listesine eklendi.`);
    asks.end(ask);
    return true;
  } catch (error) {
    fail(error);
    return false;
  }
}

/** Keep a list of YouTube under a name of its own. */
export async function keepList(ask: AskName, name: string): Promise<boolean> {
  const { way, list } = ask;
  const open = making("import");
  const kept = await keep(way === "link" ? "link" : "import", list.link, name);
  if (kept === null) return false;
  // Whoever wants a copy wants to change it.
  if (way === "copy" && asks.name === ask) open(kept);
  asks.end(ask);
  return true;
}

/** Keep the list of YouTube that `link` leads to. */
export async function keepSource(
  ask: object,
  way: "link" | "import",
  link: string,
  name: string,
): Promise<boolean> {
  const kept = await keep(way, link, name);
  if (kept !== null) asks.end(ask);
  return kept !== null;
}

/** Returns the name of the list, or null if it did not work. */
async function keep(way: "link" | "import", url: string, name: string): Promise<string | null> {
  try {
    const done = await send<{ name: string }>(live.path(`/playlists/${way}`), { name, url });
    if (way === "link") {
      say(`${nameIn(done.name)} bağlandı. Çalınca YouTube'daki güncel şarkılar gelir.`);
    } else {
      say(importedText(done as Imported));
    }
    return done.name;
  } catch (error) {
    fail(error);
    return null;
  }
}

/** Make an empty list and open it. */
export async function createList(ask: object, name: string): Promise<boolean> {
  const open = making("create");
  try {
    const done = await send<{ name: string }>(live.path("/playlists/create"), { name });
    say(`${nameIn(done.name)} oluşturuldu.`);
    if (asks.create === ask) open(done.name);
    asks.end(ask);
    return true;
  } catch (error) {
    fail(error);
    return false;
  }
}

/** Rename the list whose page is open. The page goes along. */
export async function renameList(ask: AskRename, newName: string): Promise<boolean> {
  const { entry } = route;
  try {
    const body = { name: ask.name, new_name: newName };
    const done = await send<{ name: string }>(live.path("/playlists/rename"), body);
    if (route.entry === entry) followTo(done.name);
    asks.end(ask);
    return true;
  } catch (error) {
    fail(error);
    return false;
  }
}

/** Delete the list whose page is open, and go to the others. */
export async function deleteList(ask: AskDrop): Promise<boolean> {
  const { entry } = route;
  try {
    const done = await send<{ name: string }>(live.path("/playlists/delete"), { name: ask.name });
    say(`${nameIn(done.name)} silindi.`);
    // Not if somebody has gone elsewhere. The dialog says nothing: it also closes when the live
    // state tells first that the list is gone.
    if (route.entry === entry) go(hrefOf("playlists"), true); // "back" would lead to nothing
    asks.end(ask);
    return true;
  } catch (error) {
    fail(error);
    return false;
  }
}

/** Send the bot into a voice channel. */
export async function joinChannel(ask: AskVoice, { id, name }: VoiceChannel): Promise<boolean> {
  try {
    await send(live.path("/voice/join"), { channel_id: id });
    say(`Bot ${nameIn(name)} kanalında.`);
    asks.end(ask);
    return true;
  } catch (error) {
    fail(error);
    return false;
  }
}
