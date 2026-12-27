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

test("when something changed it asks again, and shows what it has until then", async () => {
  const question = new Question<string>();
  const next = later<string>();
  question.ask("a", async () => "old", 1);
  await settle();
  question.ask("a", next.fetch, 2);
  expect(question.answer).toBe("old");
  expect(question.isOpen).toBe(false);
  next.resolve("new");
  await settle();
  expect(question.answer).toBe("new");
});

test("what it has stays if it cannot be asked again, but not if the bot refuses", async () => {
  const question = new Question<string>();
  question.ask("a", async () => "old", 1);
  await settle();
  question.ask("a", async () => Promise.reject(new ApiError("Ulaşılamıyor")), 2);
  await settle();
  expect(question.answer).toBe("old");
  expect(question.failure).toBeNull();
  question.ask("a", async () => Promise.reject(new ApiError("Yok", true)), 3);
  await settle();
  expect(question.answer).toBeNull();
  expect(question.failure).toBe("Yok");
});

test("an own change is seen at once and needs no answer", async () => {
  const question = new Question<string>();
  const fetch = vi.fn(async () => "a");
  question.ask("a", fetch);
  await settle();
  question.amend((answer) => `${answer}b`);
  expect(question.answer).toBe("ab");
  expect(fetch).toHaveBeenCalledTimes(1);
});

test("an answer that may be older than the own change is asked for again", async () => {
  const question = new Question<string>();
  const [old, young] = [later<string>(), later<string>()];
  question.ask("a", async () => "a", 1);
  await settle();
  const answers = [old, young];
  const fetch = vi.fn(async () => answers.shift()!.fetch());
  question.ask("a", fetch, 2);
  question.amend((answer) => `${answer}b`);
  old.resolve("a");
  await settle();
  expect(question.answer).toBe("ab");
  young.resolve("ab, again");
  await settle();
  expect(question.answer).toBe("ab, again");
  expect(fetch).toHaveBeenCalledTimes(2);
});
