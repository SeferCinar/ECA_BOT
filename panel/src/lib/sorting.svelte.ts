// A list of the server that can be sorted by hand: what parts/SortableList.svelte shows.

import type { MenuEntry } from "../parts/Menu.svelte";
import { Drag } from "./drag.svelte";
import { Moves } from "./moves.svelte";
import { besides, placeOf, stepOf, type Move, type Step } from "./order";

interface Options<T> {
  /** As the server has it. */
  list: () => T[];
  titleOf: (item: T) => string;
  /** Asks the server for the move, and tells whether it agreed. */
  send: (move: Move) => Promise<boolean>;
}

export class Sorting<T extends { id: string }> {
  /** The element whose children are the rows. */
  element = $state<HTMLElement>();
  /** What screen readers are told. */
  told = $state("");

  readonly #moves = new Moves();
  // While a row is dragged the list stays as it was, whatever others do meanwhile.
  #held = $state.raw<T[] | null>(null);
  readonly #waiting: T[] = $derived.by(() => this.#moves.over(this.options.list()));
  /** The list as it is to be shown. */
  readonly shown: T[] = $derived(this.#held ?? this.#waiting);

  readonly drag = new Drag({
    list: () => this.element,
    ids: () => this.shown.map((item) => item.id),
    onlift: () => (this.#held = this.shown),
    ondrop: (from, to) => {
      const seen = this.shown;
      this.#held = null;
      if (from !== to) this.move(placeOf(seen, from, to, this.#waiting));
    },
  });

  constructor(readonly options: Options<T>) {}

  /** The server has sent the list again. */
  arrived(): void {
    this.#moves.arrived();
  }

  move(move: Move): void {
    void this.#moves.make(move, () => this.options.send(move));
    const index = this.#waiting.findIndex((item) => item.id === move.id);
    if (index < 0) return;
    this.told = `${this.options.titleOf(this.#waiting[index]!)}: ${index + 1}. sırada`;
  }

  /** For the menu of a row: what a drag does, one step at a time. */
  steps(id: string): MenuEntry[] {
    // The list can change while the menu is open, so the place counts when one is chosen.
    const entry = (label: string, step: Step): MenuEntry => ({
      label,
      disabled: !stepOf(this.shown, id, step),
      onselect: () => {
        const next = stepOf(this.shown, id, step);
        if (next) this.move(next);
      },
    });
    return [entry("En üste al", "top"), entry("Yukarı", "up"), entry("Aşağı", "down")];
  }

  /** Before a row is taken away with its button: the focus goes on to the
   * menu of the one beside it, where one more Enter adds nothing. */
  leave(id: string): void {
    const next = besides(this.shown, id);
    const row = this.element?.children[this.shown.findIndex((item) => item.id === next)];
    row?.querySelector<HTMLElement>("[aria-haspopup]")?.focus();
  }
}
