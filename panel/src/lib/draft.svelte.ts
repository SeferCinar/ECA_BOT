/** What somebody types into a field, until it is done. As long as there is something, changes from
 * elsewhere do not touch the field. */
export class Draft {
  /** Null while the field shows what is saved. */
  text = $state<string | null>(null);
  #before = ""; // what was there when the typing began

  /** `saved` is what the field would show without it. */
  type(text: string, saved: string): void {
    if (this.text === null) this.#before = saved;
    this.text = text;
  }

  drop(): void {
    this.text = null;
  }

  /** On Enter, or when the field is left. Returns the text to save, null if nothing changed. */
  finish(saved: string): string | null {
    const { text } = this;
    this.text = null;
    return text === this.#before || text === saved ? null : text;
  }
}
