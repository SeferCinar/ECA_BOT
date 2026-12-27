import { untrack } from "svelte";
import { textOf } from "./toasts.svelte";

/** Something that a page asks the bot, and the answer. It outlives the page if it is kept in a
 * module: then going back shows the answer again without asking. */
export class Question<T> {
  /** Null as long as there is none. */
  answer = $state.raw<T | null>(null);
  /** Why there is none, in words for the page. */
  failure = $state.raw<string | null>(null);

  // Not for the page: an $effect that asks must not run again because of the answer.
  #about: string | null = null;
  #hasFailed = false;
  #fetch: (() => Promise<T>) | null = null;
  #number = 0;

  /** Whether the answer is still awaited. */
  get isOpen(): boolean {
    return this.answer === null && this.failure === null;
  }

  /** `about` tells questions apart: the same one is not asked twice, unless it failed. */
  ask(about: string, fetch: () => Promise<T>): void {
    if (about === this.#about && !this.#hasFailed) return;
    this.#about = about;
    this.#fetch = fetch;
    this.again();
  }

  /** For the button after a failure. */
  again(): void {
    if (this.#fetch) void this.#run(this.#fetch);
  }

  async #run(fetch: () => Promise<T>): Promise<void> {
    const number = ++this.#number;
    this.answer = this.failure = null;
    this.#hasFailed = false;
    try {
      const answer = await untrack(fetch);
      if (number === this.#number) this.answer = answer;
    } catch (error) {
      if (number !== this.#number) return; // nobody waits for it any more
      this.#hasFailed = true;
      this.failure = textOf(error);
    }
  }
}
