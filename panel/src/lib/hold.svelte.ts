const SETTLE = 300; // ms until the live state has what was just set

interface Options {
  /** What the value is about, for example the song. If it is another one when the slider is let
   * go, the value meant the old one and nothing is sent. */
  of: () => unknown;
  /** Whether the slider is still on the page. */
  isHere: () => boolean;
  send: (value: number) => Promise<unknown>;
}

/** A slider in somebody's hand: it shows the value of the hand and sends it once, at the end. */
export class Hold {
  #value = $state<number | null>(null);
  #of = $state.raw<unknown>();
  #isTaken = false;
  #sent = 0;

  constructor(readonly options: Options) {}

  /** The value to show instead of that of the server, null if there is none. */
  get value(): number | null {
    return this.#of === this.options.of() ? this.#value : null;
  }

  take(value: number): void {
    if (!this.#isTaken) this.#of = this.options.of();
    this.#isTaken = true;
    this.#value = value;
  }

  async release(): Promise<void> {
    // A focused element that is taken away gets its "blur" while it is still there.
    await Promise.resolve();
    if (!this.#isTaken) return;
    this.#isTaken = false;
    const value = this.value;
    if (value === null || !this.options.isHere()) {
      this.#value = null;
      return;
    }
    const number = ++this.#sent;
    await this.options.send(value);
    setTimeout(() => {
      if (number === this.#sent && !this.#isTaken) this.#value = null;
    }, SETTLE);
  }
}
