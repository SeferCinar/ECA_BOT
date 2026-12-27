import { untrack } from "svelte";
import { ApiError } from "./api";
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
  #state: unknown = null;
  #hasFailed = false;
  #isRunning = false;
  #fetch: (() => Promise<T>) | null = null;
  #number = 0;

  /** Whether the answer is still awaited. */
  get isOpen(): boolean {
    return this.answer === null && this.failure === null;
  }

  /** `about` tells questions apart: the same one is not asked twice, unless it failed or `state`
   * is another one. Then the answer can be another one too, and the old one stays until it comes. */
  ask(about: string, fetch: () => Promise<T>, state: unknown = null): void {
    const isSame = about === this.#about && !this.#hasFailed;
    if (isSame && state === this.#state) return;
    this.#about = about;
    this.#state = state;
    this.#fetch = fetch;
    void this.#run(fetch, isSame);
  }

  /** For the button after a failure. */
  again(): void {
    if (this.#fetch) void this.#run(this.#fetch, false);
  }

  /** Something was changed from here: show it without asking. An answer that is on its way can be
   * older than the change, so that one is asked for again, unless it `isKnown` to be right. */
  amend(change: (answer: T) => T, isKnown = false): void {
    const answer = untrack(() => this.answer);
    if (answer !== null) this.answer = change(answer);
    if (this.#isRunning && this.#fetch && !isKnown) void this.#run(this.#fetch, true);
  }

  async #run(fetch: () => Promise<T>, isQuiet: boolean): Promise<void> {
    const number = ++this.#number;
    if (!isQuiet) this.answer = this.failure = null;
    this.#hasFailed = false;
    this.#isRunning = true;
    try {
      const answer = await untrack(fetch);
      if (number === this.#number) this.answer = answer;
    } catch (error) {
      if (number !== this.#number) return; // nobody waits for it any more
      // What is there is better than nothing, unless the bot says that it is no longer true.
      const isWrong = error instanceof ApiError && error.isRefusal;
      if (isQuiet && this.answer !== null && !isWrong) return;
      this.#hasFailed = true;
      this.answer = null;
      this.failure = textOf(error);
    } finally {
      if (number === this.#number) this.#isRunning = false;
    }
  }
}
