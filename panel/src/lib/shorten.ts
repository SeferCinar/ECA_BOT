import type { Attachment } from "svelte/attachments";

/** The longest beginning of `text` with "…" that fits, or all of it. */
export function shorten(text: string, fits: (text: string) => boolean): string {
  if (fits(text)) return text;
  const signs = Array.from(new Intl.Segmenter().segment(text), ({ segment }) => segment);
  const cut = (count: number) => `${signs.slice(0, count).join("").trimEnd()}…`;
  let [good, bad] = [0, signs.length];
  while (bad - good > 1) {
    const middle = (good + bad) >> 1;
    if (fits(cut(middle))) good = middle;
    else bad = middle;
  }
  return cut(good);
}

/** Gives an element `text` in at most `most` lines. For large titles: their lines are so close
 * that `line-clamp` shows the dots of the first line that it cuts off. */
export function inLines(text: string, most: number): Attachment<HTMLElement> {
  return (element) => {
    let width = -1;
    const fill = () => {
      const line = parseFloat(getComputedStyle(element).lineHeight);
      element.textContent = shorten(text, (text) => {
        element.textContent = text;
        return Math.round(element.scrollHeight / line) <= most;
      });
    };
    const watch = new ResizeObserver(() => {
      if (element.clientWidth === width) return; // only the height changed, by our own doing
      width = element.clientWidth;
      fill();
    });
    fill();
    watch.observe(element);
    let isHere = true;
    void document.fonts.ready.then(() => isHere && fill());
    return () => {
      isHere = false;
      watch.disconnect();
    };
  };
}
