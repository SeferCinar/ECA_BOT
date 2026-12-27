import { expect, test } from "vitest";
import { shorten } from "./shorten";

const upTo = (length: number) => (text: string) => text.length <= length;

test("what fits stays", () => expect(shorten("Son Vapur", upTo(9))).toBe("Son Vapur"));

test("as much as fits, with the sign for more", () => {
  expect(shorten("Bütün Üzgün Şarkılar", upTo(9))).toBe("Bütün Üz…");
  expect(shorten("Bütün Üzgün Şarkılar", upTo(7))).toBe("Bütün…"); // no space before it
});

test("emoji are not cut in two", () => {
  expect(shorten("ab👩‍🚀cd", upTo(6))).toBe("ab…");
});

test("nothing fits", () => expect(shorten("abc", () => false)).toBe("…"));
