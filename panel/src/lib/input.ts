// What somebody types or pastes into the search box.

export type InputKind = "song-link" | "list-link" | "text";

const PAUSE = 400; // ms without a key after which a text is searched
const LEAST = 2; // characters that are searched without Enter

// As in eca_bot/youtube/links.py, which decides in the end.
const YOUTUBE_HOSTS = new Set([
  "youtube.com",
  "www.youtube.com",
  "m.youtube.com",
  "music.youtube.com",
  "youtu.be",
  "youtube-nocookie.com",
  "www.youtube-nocookie.com",
]);
const ID = /^[A-Za-z0-9_-]+$/;

/** What the bot will take it for. A video inside a list stands for that one song. */
export function kindOf(text: string): InputKind {
  const link = linkIn(text);
  if (!link) return "text";
  return listOf(link) === null ? "song-link" : "list-link";
}

/** The id of the playlist or album that `text` is a link to, for explore/collection. */
export function listIn(text: string): string | null {
  const link = linkIn(text);
  return link && listOf(link);
}

function linkIn(text: string): URL | null {
  let link = text.trim();
  if (link.startsWith("<") && link.endsWith(">")) link = link.slice(1, -1);
  if (YOUTUBE_HOSTS.has(link.split("/")[0]!.toLowerCase())) link = `https://${link}`;
  // URL is more generous than the bot: it also takes "https:x" and spaces.
  if (!/^https?:\/\/[^\s/?#]\S*$/i.test(link)) return null;
  try {
    return new URL(link);
  } catch {
    return null;
  }
}

function listOf(link: URL): string | null {
  if (!YOUTUBE_HOSTS.has(link.hostname) || link.hostname === "youtu.be") return null;
  const [page, id, ...rest] = link.pathname.split("/").filter(Boolean);
  const param = (name: string) => link.searchParams.getAll(name).find(Boolean);
  let list: string | undefined;
  if (page === "browse" && !rest.length) list = id;
  else if (id === undefined && (page === "playlist" || (page === "watch" && !param("v")))) {
    list = param("list");
  }
  return list !== undefined && ID.test(list) ? list : null;
}

/** Searches while somebody types: once after each pause, and never for a link, which has to be
 * sent on purpose. */
export class Typing {
  #timer: ReturnType<typeof setTimeout> | undefined;

  constructor(readonly search: (text: string) => void) {}

  /** `text` is what the box has now. */
  typed(text: string): void {
    this.stop();
    const wanted = text.trim();
    if (kindOf(wanted) !== "text" || isUnfinishedLink(wanted)) return;
    if ([...wanted].length < LEAST) return;
    this.#timer = setTimeout(() => this.search(wanted), PAUSE);
  }

  stop(): void {
    clearTimeout(this.#timer);
  }
}

function isUnfinishedLink(text: string): boolean {
  return /^<?(https?:|www\.)/i.test(text);
}
