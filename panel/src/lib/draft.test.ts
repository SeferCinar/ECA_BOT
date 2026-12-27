import { expect, test } from "vitest";
import { Draft } from "./draft.svelte";

test("what was typed is saved once, when it is done", () => {
  const draft = new Draft();
  expect(draft.text).toBeNull();
  draft.type("1", "5");
  draft.type("12", "5");
  expect(draft.text).toBe("12");
  expect(draft.finish("5")).toBe("12");
  expect(draft.text).toBeNull();
  expect(draft.finish("5")).toBeNull(); // Enter, and then the field is left
});

test("what is as before is not saved", () => {
  const draft = new Draft();
  draft.type("", "5");
  draft.type("5", "5");
  expect(draft.finish("5")).toBeNull();
  draft.type("", "5");
  draft.type("5", "7"); // somebody else changed it meanwhile, which was not to be seen
  expect(draft.finish("7")).toBeNull();
  draft.type("7", "5");
  expect(draft.finish("7")).toBeNull();
});

test("Escape brings back what is saved", () => {
  const draft = new Draft();
  draft.type("12", "5");
  draft.drop();
  expect(draft.text).toBeNull();
  expect(draft.finish("5")).toBeNull();
});
