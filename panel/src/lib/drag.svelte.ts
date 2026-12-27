// Dragging the rows of a list with the mouse or a finger. It knows nothing about what is in the
// rows. They all have the same height, and their list does not change while one is dragged.

import { shiftOf, targetOf } from "./order";

const THRESHOLD = 4; // px, a click may tremble that much
const EDGE = 56; // px at the ends of the list's window in which it scrolls
const SPEED = 0.9; // px per ms, at most

interface Options {
  /** The element whose children are the rows. */
  list: () => HTMLElement | undefined;
  ids: () => string[];
  /** The row was picked up: from now on, keep the list as it is. */
  onlift: () => void;
  /** It was let go. If it was put back, or with Escape, `from` and `to` are the same. */
  ondrop: (from: number, to: number) => void;
}

export class Drag {
  /** The place that the dragged row had and the one it would get; -1 while there is none. */
  from = $state(-1);
  to = $state(-1);
  #top = $state(0); // of the dragged row, from the top of the list
  #height = $state(0); // of a row

  #id = "";
  #pointer = -1;
  #x = 0;
  #y = 0; // where the pointer is
  #startY = 0;
  #grip = 0; // px from the top of the row to the pointer
  #frame = 0;
  #frameAt = 0;
  #listening: AbortController | undefined;

  constructor(readonly options: Options) {}

  get isActive(): boolean {
    return this.from >= 0;
  }

  /** For the style of the row at `index`: moves it away from its place. */
  transformOf(index: number): string | null {
    if (!this.isActive) return null;
    const isDragged = index === this.from;
    const way = isDragged
      ? this.#top - this.from * this.#height
      : shiftOf(index, this.from, this.to, this.#height);
    return way ? `translateY(${way}px)` : null;
  }

  /** For `onpointerdown` of a row. A finger has to take the part with `data-grip`, which needs
   * `touch-action: none`: everywhere else it scrolls. The mouse can take the row anywhere. */
  press(event: PointerEvent, id: string): void {
    const target = event.target as Element;
    if (event.button !== 0 || this.#pointer >= 0 || target.closest("button, a, input")) return;
    if (event.pointerType === "touch" && !target.closest("[data-grip]")) return;
    this.#id = id;
    this.#pointer = event.pointerId;
    this.#x = event.clientX;
    this.#y = this.#startY = event.clientY;
    const { signal } = (this.#listening = new AbortController());
    const listen = <K extends keyof WindowEventMap>(
      name: K,
      listener: (event: WindowEventMap[K]) => void,
    ) => window.addEventListener(name, listener, { signal, capture: true });
    listen("pointermove", (event) => this.#move(event));
    listen("pointerup", (event) => event.pointerId === this.#pointer && this.#end(this.to));
    listen("pointercancel", (event) => event.pointerId === this.#pointer && this.cancel());
    listen("keydown", (event) => this.#type(event));
  }

  /** Put the row back. Also for when the list goes away. */
  cancel(): void {
    this.#end(this.from);
  }

  #move(event: PointerEvent): void {
    if (event.pointerId !== this.#pointer) return;
    this.#y = event.clientY;
    if (!this.isActive) {
      const way = Math.hypot(event.clientX - this.#x, event.clientY - this.#startY);
      if (way < THRESHOLD || !this.#lift()) return;
    }
    this.#follow();
  }

  #lift(): boolean {
    const list = this.options.list();
    const index = this.options.ids().indexOf(this.#id);
    const row = list?.children[index]?.getBoundingClientRect();
    if (!list || !row) {
      this.#release(); // the row went away before it moved
      return false;
    }
    this.options.onlift();
    // Goes on outside of the window too.
    list.setPointerCapture(this.#pointer);
    this.#height = row.height;
    this.#grip = this.#startY - row.top;
    this.from = this.to = index;
    this.#frameAt = performance.now();
    this.#scroll(windowOf(list), this.#frameAt);
    return true;
  }

  #follow(): void {
    const list = this.options.list();
    if (!list) return;
    const count = this.options.ids().length;
    const top = this.#y - this.#grip - list.getBoundingClientRect().top;
    this.#top = Math.max(0, Math.min(top, (count - 1) * this.#height));
    this.to = targetOf(this.#top, this.#height, count);
  }

  /** In every frame until the row is let go. */
  #scroll(element: Element, now: number): void {
    const passed = Math.max(0, now - this.#frameAt);
    this.#frameAt = now;
    const { top, bottom } = element.getBoundingClientRect();
    const above = Math.max(0, top) + EDGE - this.#y;
    const below = this.#y - (Math.min(innerHeight, bottom) - EDGE);
    const wanted = above > 0 ? -above : Math.max(0, below);
    if (wanted) {
      element.scrollTop += (Math.max(-EDGE, Math.min(EDGE, wanted)) / EDGE) * SPEED * passed;
      this.#follow();
    }
    this.#frame = requestAnimationFrame((now) => this.#scroll(element, now));
  }

  #type(event: KeyboardEvent): void {
    if (event.key !== "Escape" || !this.isActive) return;
    event.stopPropagation(); // it is not for a dialog around the list
    event.preventDefault();
    this.cancel();
  }

  #end(to: number): void {
    const from = this.from;
    this.#release();
    if (from < 0) return;
    this.from = this.to = -1;
    this.options.ondrop(from, to);
  }

  #release(): void {
    this.#listening?.abort();
    cancelAnimationFrame(this.#frame);
    this.#pointer = -1;
  }
}

/** The element that scrolls the list. */
function windowOf(list: Element): Element {
  for (let element = list.parentElement; element; element = element.parentElement) {
    if (/auto|scroll/.test(getComputedStyle(element).overflowY)) return element;
  }
  return document.documentElement;
}
