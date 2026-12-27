// What a press with the pointer or a key must not do besides.

const PATIENCE = 500; // ms from the end of a press to its click: some browsers wait on a phone

/** For a press that closed something, called on its pointerdown: the click that belongs to it does
 * nothing else. Every other click counts, also if this one never comes. */
export function swallowClick(page: EventTarget = window): void {
  const listening = new AbortController();
  const options = { signal: listening.signal, capture: true };
  let timer: ReturnType<typeof setTimeout> | undefined;

  function end() {
    clearTimeout(timer);
    listening.abort();
  }

  function swallow(event: Event) {
    if ((event as MouseEvent).detail === 0) return; // by a key, not by the pointer
    event.preventDefault();
    event.stopImmediatePropagation();
    end();
  }

  page.addEventListener("click", swallow, options);
  page.addEventListener("pointerup", () => (timer = setTimeout(end, PATIENCE)), options);
  page.addEventListener("pointercancel", end, options); // it has become a scroll
  page.addEventListener("pointerdown", end, options); // the next press
}

/** Holding Enter would press a button again and again, and add a song each time. */
export function pressOnce(event: KeyboardEvent): void {
  const isText = (event.target as Element | null)?.tagName === "TEXTAREA";
  if (event.repeat && event.key === "Enter" && !isText) event.preventDefault();
}
