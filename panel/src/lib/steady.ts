interface Now {
  /** What the value is about, for example the song. */
  of: unknown;
  /** Whether somebody is moving it. */
  isHeld: boolean;
  hasFocus: boolean;
}

/** What a screen reader is told of a value that goes on by itself, like the place in a song.
 * With the focus on it each change is read aloud: then only those are told that somebody makes, or
 * that come with another song. */
export class Steady {
  #told = 0;
  #of: unknown;

  next(value: number, { of, isHeld, hasFocus }: Now): number {
    if (!hasFocus || isHeld || of !== this.#of) this.#told = value;
    this.#of = of;
    return this.#told;
  }
}
