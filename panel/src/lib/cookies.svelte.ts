// The cookie file of YouTube: what is known of it, and uploading another one. It is the login of
// an account, so nothing here looks into it, and it is not kept.

import { ApiError, SessionExpired, Unanswered, upload as sendFile } from "./api";
import { sizeOf, whenOf } from "./format";
import { live } from "./live.svelte";
import { askLog } from "./logbook.svelte";
import { route } from "./route.svelte";
import { fail, say, textOf } from "./toasts.svelte";
import type { Cookies, Health, LiveEvent } from "./types";

const PATIENCE = 300; // seconds to wait for the outcome after the connection was cut

const STATES: Record<NonNullable<Cookies["state"]>, string> = {
  missing: "Dosya yok, bot YouTube'u çerezsiz kullanıyor.",
  useless: "Dosyada geçerli çerez yok.",
  "no login": "Dosyada YouTube oturumu yok.",
  untested: "Dosya henüz denenmedi.",
  usable: "Çalışıyor.",
};
const PROBLEMS: Record<string, string> = {
  cookies: "Çalışmıyor: YouTube bu çerezleri geçersiz sayıyor.",
  bot_check: "YouTube bot doğrulaması istiyor.",
  blocked: "YouTube şu an botun isteklerini engelliyor.",
};

/** The state of the file in words. `today` is now.today. */
export function stateOf(health: Health | null, today: number): { text: string; isBad: boolean } {
  if (!health) return { text: "Durum yükleniyor.", isBad: false };
  const { problem, since, cookies } = health;
  if (cookies.state === null) return { text: "Durum henüz bilinmiyor.", isBad: false };
  const words: string[] = [];
  // With a problem nobody can say that it works.
  if (!problem || cookies.state !== "usable") words.push(STATES[cookies.state]);
  if (problem) words.push(PROBLEMS[problem] ?? "YouTube'da bir sorun var.");
  if (problem && since) words.push(`Başlangıcı: ${whenOf(since * 1000, today)}.`);
  const isBad = !!problem || cookies.state === "useless" || cookies.state === "no login";
  return { text: words.join(" "), isBad };
}

/** Why these files cannot even be sent, null if they can. All else is for the server to say.
 * `most` is in bytes, null if it is not known. */
export function objectionTo(files: ArrayLike<File>, most: number | null): string | null {
  if (files.length !== 1) return "Yalnızca bir dosya seç: cookies.txt.";
  if (most !== null && files[0]!.size > most) {
    return `Dosya çok büyük, en fazla ${sizeOf(most)} olabilir.`;
  }
  return null;
}

/** The bot tries a new file before it answers, which can take longer than Cloudflare waits. So
 * after a cut the bot goes on, and the live state tells how it ended. */
export class Upload {
  /** "unsure": the connection was cut, the bot may be trying the file. */
  step = $state<"sending" | "unsure" | null>(null);
  /** The text is that of the server. It can also be about a file that does not work. */
  result = $state.raw<{ text: string; isRefused: boolean } | null>(null);

  #began = 0; // ms, by the clock of the bot
  #asked = -1; // live.changes.events when the log was asked
  #timer: ReturnType<typeof setTimeout> | undefined;

  async send(file: File): Promise<void> {
    if (this.step) return;
    this.step = "sending";
    this.result = null;
    this.#began = Date.now() + live.ahead;
    try {
      const { text } = await sendFile<{ text: string }>("/cookies", file);
      this.#end(text, false);
    } catch (error) {
      if (error instanceof Unanswered) this.#wait();
      else this.#end(textOf(error), true, error instanceof SessionExpired);
    }
  }

  /** For an $effect of the App: whether the bot is done with a file whose answer was lost. */
  look(): void {
    if (this.step !== "unsure") return;
    this.#find(live.events);
    // What happened without a connection is only in the log.
    const { events } = live.changes;
    if (this.step !== "unsure" || events === this.#asked) return;
    this.#asked = events;
    askLog(new URLSearchParams({ kind: "command", limit: "50" })).then(
      (stored) => this.#find(stored),
      () => {}, // the next connection asks again
    );
  }

  /** The page goes, and with it what it had to tell. */
  forget(): void {
    if (!this.step) this.result = null;
  }

  #wait(): void {
    this.step = "unsure";
    this.#asked = -1;
    this.#timer = setTimeout(() => {
      const text = "Sonuç öğrenilemedi. Yukarıdaki durum değişmediyse dosyayı yeniden yükle.";
      this.#end(text, true);
    }, PATIENCE * 1000);
    this.look();
  }

  #find(events: LiveEvent[]): void {
    const end = events.find(
      ({ kind, ts, data }) =>
        kind === "command" && data.action === "cookies" && ts * 1000 >= this.#began,
    );
    if (!end || this.step !== "unsure") return;
    const { error } = end.data;
    if (typeof error === "string") this.#end(error, true);
    else this.#end("Bot dosyayı aldı ve denedi. Sonuç yukarıdaki durumda.", false);
  }

  #end(text: string, isRefused: boolean, isKnown = false): void {
    clearTimeout(this.#timer);
    this.step = null;
    this.result = { text, isRefused };
    if (route.page === "settings" || isKnown) return;
    if (isRefused) fail(new ApiError(text));
    else say(text);
  }
}

export const upload = new Upload();
