import { withMove, type Move } from "./order";

const WAIT = 1000; // ms for the list of the server after its answer

/** Moves in a list of the server that it has not confirmed yet, so that a drop is seen at once.
 *
 * Show `over(list)` instead of the list, and call `arrived()` whenever the server sent another.
 */
export class Moves {
  #open = $state.raw<{ move: Move; answered: boolean }[]>([]);

  over<T extends { id: string }>(list: T[]): T[] {
    return this.#open.reduce((list, { move }) => withMove(list, move), list);
  }

  /** `send` asks the server for the move, and tells whether it agreed. */
  async make(move: Move, send: () => Promise<boolean>): Promise<void> {
    const entry = { move, answered: false };
    this.#open = [...this.#open, entry];
    const close = () => (this.#open = this.#open.filter((other) => other !== entry));
    if (!(await send())) {
      close();
      return;
    }
    entry.answered = true;
    setTimeout(close, WAIT); // the list can also have come before the answer
  }

  arrived(): void {
    if (this.#open.some((entry) => entry.answered)) {
      this.#open = this.#open.filter((entry) => !entry.answered);
    }
  }
}
