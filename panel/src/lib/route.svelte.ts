// Which page is open. The address has it, "#/playlist?name=...", so that "back" works.

/** All pages, and what they are called in the menu. */
export const PAGES = {
  play: "Çal",
  explore: "Keşfet",
  collection: "Keşfet",
  playlists: "Listeler",
  playlist: "Listeler",
  history: "Geçmiş",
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

let current = $state.raw<Route>(parse(globalThis.location?.hash ?? ""));

export const route = {
  get page() {
    return current.page;
  },
  get query() {
    return current.query;
  },
};

globalThis.window?.addEventListener("hashchange", () => (current = parse(location.hash)));
