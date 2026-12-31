import { collection, nameOf } from "./explore";
import { opened } from "./lists.svelte";
import { PAGES, route } from "./route.svelte";

/** What is open, for the title of the window and for screen readers: a list by its own name, all
 * else as in the menu. Only the title of a list of YouTube has to be waited for. */
export function nameNow(): string {
  const name = PAGES[route.page];
  if (route.page === "playlist") return opened.name || name;
  if (route.page === "collection" && collection.answer) return nameOf(collection.answer);
  return name;
}
