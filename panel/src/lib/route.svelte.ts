// Which page is open. The address has it, "#/playlist?name=...", so that "back" works.

/** All pages and their names. Those of the same name as another one are behind it in the menu. */
export const PAGES = {
  play: "Çal",
  explore: "Keşfet",
  collection: "Keşfet",
  playlists: "Listeler",
  playlist: "Listeler",
  favorites: "Ortak favoriler",
  blocks: "Autoplay'de çalmayanlar",
  history: "Geçmiş",
  stats: "İstatistik",
  logs: "Loglar",
  settings: "Ayarlar",
  more: "Diğer",
};

export type Page = keyof typeof PAGES;

export interface Route {
  page: Page;
  query: URLSearchParams;
}

export function parse(hash: string): Route {
  const [name = "", query] = hash.replace(/^#\/?/, "").split(/\?(.*)/s);
  const page = Object.hasOwn(PAGES, name) ? (name as Page) : "play";
  return { page, query: new URLSearchParams(query) };
}

/** For links: `<a href={hrefOf("playlist", { name })}>`. */
export function hrefOf(page: Page, query: Record<string, string> = {}): string {
  const text = new URLSearchParams(query).toString();
  return `#/${page}${text && `?${text}`}`;
}

let last = 0; // number of an entry
let current = $state.raw<Route>(parse(globalThis.location?.hash ?? ""));
let entry = $state(globalThis.window ? entryNow() : 0);
let visit = $state(0);

export const route = {
  get page() {
    return current.page;
  },
  get query() {
    return current.query;
  },
  /** Names this step in the history of the browser. Going back leads to the same number. */
  get entry() {
    return entry;
  },
  /** Goes up each time the browser goes somewhere, also if that is `instead` of this step. */
  get visit() {
    return visit;
  },
};

/** Go to an address of hrefOf() without a link. `instead`: "back" will not lead here again. */
export function go(href: string, instead = false): void {
  if (instead) history.replaceState(history.state, "", href);
  else history.pushState(null, "", href);
  arrive(); // nothing else tells of it
}

/** What the open page is about is called otherwise now. Nobody goes anywhere. */
export function rename(href: string): void {
  history.replaceState(history.state, "", href);
  current = parse(location.hash);
}

function arrive(): void {
  current = parse(location.hash);
  entry = entryNow();
  visit++;
}

function entryNow(): number {
  const known: unknown = history.state?.entry;
  if (typeof known === "number") return known;
  // The time, so that no number of before the page was loaded again comes back.
  const next = Math.max(Date.now(), last + 1);
  last = next;
  history.replaceState({ entry: next }, "");
  return next;
}

globalThis.window?.addEventListener("hashchange", arrive);
