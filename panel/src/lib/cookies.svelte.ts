// The cookie file of YouTube: what is known of it, and uploading another one. It is the login of
// an account, so nothing here looks into it, and it is not kept.

import { ApiError, SessionExpired, Unanswered, upload as sendFile } from "./api";
import { sizeOf, whenOf } from "./format";
import { live } from "./live.svelte";
import { askLog } from "./logbook.svelte";
import { route } from "./route.svelte";
import { fail, say, textOf } from "./toasts.svelte";
import type { Cookies, Health, LiveEvent } from "./types";

const PATIENCE = 300_000; // ms to wait for the outcome after the connection was cut
const ARRIVAL = 5000; // ms in which the bot tells that it has the file
// These texts can also be read on other pages.
const PLACE = "Ayarlar → YouTube çerezi bölümündeki";

const STATES: Record<NonNullable<Cookies["state"]>, string> = {
  missing: "Dosya yok, bot YouTube'u çerezsiz kullanıyor.",
  useless: "Dosyada geçerli çerez yok.",
  "no login": "Dosyada YouTube oturumu yok.",
  unproven: "Dosyanın çalışıp çalışmadığı henüz bilinmiyor.",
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
 * after a cut the bot may go on. Its events tell whether it has the file, and how it ended. */
export class Upload {
  /** After a cut: "unsure" until it is known whether the bot has the file, then "trying". */
  step = $state<"sending" | "unsure" | "trying" | null>(null);
  /** The text is that of the server. It can also be about a file that does not work. */
  result = $state.raw<{ text: string; isRefused: boolean } | null>(null);

  #id = ""; // it is in the events about this upload: there may be others, from other tabs
  #asked = -1; // live.changes.events when the log was asked
  #patience: ReturnType<typeof setTimeout> | undefined;
  #arrival: ReturnType<typeof setTimeout> | undefined;

  async send(file: File): Promise<void> {
    if (this.step) return;
    this.step = "sending";
    this.result = null;
    this.#id = newId();
    try {
      const { text } = await sendFile<{ text: string }>("/cookies", file, {
        "X-Upload-Id": this.#id,
      });
      this.#end(text, false);
    } catch (error) {
      if (error instanceof Unanswered) this.#wait();
      else this.#end(textOf(error), true, error instanceof SessionExpired);
    }
  }

  /** For an $effect of the App: what the bot tells about a file whose answer was lost. */
  look(): void {
    if (!this.#isWaiting) return;
    this.#find(live.events);
    const { events } = live.changes;
    if (live.status !== "open") {
      this.#expect(false); // the bot could not tell that it has the file
      return;
    }
    if (this.step === "unsure") this.#expect(true);
    // What happened without a connection is only in the log.
    if (!this.#isWaiting || events === this.#asked) return;
    this.#asked = events;
    void this.#readLog(); // if that fails, the next connection asks again
  }

  /** Do not wait for the outcome any more. The bot goes on if it has the file. */
  stop(): void {
    if (this.#isWaiting) this.#rest();
  }

  /** The page goes, and with it what it had to tell. */
  forget(): void {
    if (!this.step) this.result = null;
  }

  get #isWaiting(): boolean {
    return this.step === "unsure" || this.step === "trying";
  }

  #wait(): void {
    this.step = "unsure";
    this.#asked = -1;
    this.#patience = setTimeout(() => {
      this.#end(`Sonuç öğrenilemedi. ${PLACE} durum değişmediyse dosyayı yeniden yükle.`, true);
    }, PATIENCE);
    this.look();
  }

  /** The bot tells at once that it has a file. So if it does not, the file never got there. */
  #expect(isDue: boolean): void {
    if (isDue && this.#arrival !== undefined) return;
    clearTimeout(this.#arrival);
    this.#arrival = isDue ? setTimeout(() => void this.#miss(), ARRIVAL) : undefined;
  }

  async #miss(): Promise<void> {
    const id = this.#id;
    const isRead = await this.#readLog();
    if (id !== this.#id || this.step !== "unsure") return;
    this.#expect(false);
    if (isRead) this.#end("Dosya bota ulaşmadı. Dosyayı yeniden seçip tekrar dene.", true);
    else this.look();
  }

  async #readLog(): Promise<boolean> {
    const query = new URLSearchParams({ kind: "command", level: "debug", limit: "50" });
    query.append("kind", "cookies_received");
    try {
      this.#find(await askLog(query));
      return true;
    } catch {
      return false;
    }
  }

  #find(events: LiveEvent[]): void {
    if (!this.#isWaiting) return;
    const own = events.filter(({ data }) => data.upload === this.#id);
    const end = own.find(({ kind }) => kind === "command");
    if (end) {
      const { error } = end.data;
      if (typeof error === "string") this.#end(error, true);
      else this.#end(`Bot dosyayı aldı ve denedi. ${PLACE} durum sonucu gösterir.`, false);
    } else if (own.length) {
      this.#expect(false);
      this.step = "trying";
    }
  }

  #rest(): void {
    clearTimeout(this.#patience);
    this.#expect(false);
    this.step = null;
  }

  #end(text: string, isRefused: boolean, isKnown = false): void {
    this.#rest();
    this.result = { text, isRefused };
    if (route.page === "settings" || isKnown) return;
    if (isRefused) fail(new ApiError(text));
    else say(text);
  }
}

/** Not crypto.randomUUID(), which is missing if the panel is opened without HTTPS. */
function newId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export const upload = new Upload();
