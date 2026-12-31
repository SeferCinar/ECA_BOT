/** What gets the focus when another page has opened, for the keyboard and for screen readers: the
 * `link` that led away from it, else its beginning, which says its name. Null if the focus stays:
 * whoever types goes on typing, and what the page itself has chosen counts. */
export function landing(
  active: Element | null,
  main: HTMLElement,
  link: string | null | undefined,
): HTMLElement | null {
  if (active !== main && active?.closest("main, form, dialog[open]")) return null;
  const links = link ? [...main.querySelectorAll("a")] : [];
  return links.find((other) => other.getAttribute("href") === link) ?? main;
}

/** For when what had the focus goes away or is done with. On a phone it closes the keyboard. */
export function focusPage(): void {
  document.querySelector("main")?.focus({ preventScroll: true });
}
