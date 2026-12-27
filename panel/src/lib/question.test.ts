import { expect, test, vi } from "vitest";
import { ApiError } from "./api";
import { Question } from "./question.svelte";

/** Answers that come when the test wants. */
function later<T>() {
  let resolve!: (answer: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((good, bad) => ([resolve, reject] = [good, bad]));
  return { fetch: vi.fn(() => promise), resolve, reject };
}
const settle = () => new Promise((resolve) => setTimeout(resolve));

test("an older answer does not replace a newer one", async () => {
  const question = new Question<string>();
  const [old, young] = [later<string>(), later<string>()];
  question.ask("a", old.fetch);
  question.ask("ab", young.fetch);
  young.resolve("of ab");
  await settle();
  old.resolve("of a");
  await settle();
  expect(question.answer).toBe("of ab");
});

test("an older failure is no news either", async () => {
  const question = new Question<string>();
  const [old, young] = [later<string>(), later<string>()];
  question.ask("a", old.fetch);
  question.ask("ab", young.fetch);
  old.reject(new ApiError("Olmadı"));
  await settle();
  expect(question.isOpen).toBe(true);
  young.resolve("of ab");
  await settle();
  expect(question.failure).toBeNull();
  expect(question.answer).toBe("of ab");
});

test("the same is asked once and its answer kept", async () => {
  const question = new Question<string>();
  const { fetch, resolve } = later<string>();
  question.ask("a", fetch);
  question.ask("a", fetch);
  resolve("of a");
  await settle();
  question.ask("a", fetch);
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(question.answer).toBe("of a");
});

test("another question takes the old answer away", async () => {
  const question = new Question<string>();
  question.ask("a", async () => "of a");
  await settle();
  question.ask("b", later<string>().fetch);
  expect(question.answer).toBeNull();
  expect(question.isOpen).toBe(true);
});

test("after a failure it can be asked again", async () => {
  const question = new Question<string>();
  const fetch = vi.fn(async () => "of a").mockRejectedValueOnce(new ApiError("Olmadı"));
  question.ask("a", fetch);
  await settle();
  expect(question.failure).toBe("Olmadı");
  expect(question.isOpen).toBe(false);
  question.again();
  expect(question.failure).toBeNull();
  await settle();
  expect(question.answer).toBe("of a");
});

test("whoever opens the page after a failure asks anew", async () => {
  const question = new Question<string>();
  const fetch = vi.fn(async () => "of a").mockRejectedValueOnce(new ApiError("Olmadı"));
  question.ask("a", fetch);
  await settle();
  question.ask("a", fetch);
  await settle();
  expect(question.answer).toBe("of a");
});
