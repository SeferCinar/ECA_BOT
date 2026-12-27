// What follows from the answers in the dialogs of parts/Asks.svelte. Each function sends one
// request about what was asked, whatever is open by now, and ends its own question if it worked.

import { importedText, nameIn, type Imported } from "./added";
import { send } from "./api";
import { asks, type AskList, type AskName, type AskVoice } from "./asks.svelte";
import { live } from "./live.svelte";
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
  const body = { name, url: ask.list.link };
  try {
    if (ask.way === "link") {
      const done = await send<{ name: string }>(live.path("/playlists/link"), body);
      say(`${nameIn(done.name)} bağlandı. Çalınca YouTube'daki güncel şarkılar gelir.`);
    } else {
      say(importedText(await send<Imported>(live.path("/playlists/import"), body)));
    }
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
