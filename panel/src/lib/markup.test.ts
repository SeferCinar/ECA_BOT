import { expect, test } from "vitest";
import { escaped, pieces } from "./markup";

const plain = (text: string) => ({ text, bold: false, code: false });
const bold = (text: string) => ({ text, bold: true, code: false });
const code = (text: string) => ({ text, bold: false, code: true });

test("bold and code", () => {
  expect(pieces("**Genel** kanalına `1:30` yaz")).toEqual([
    bold("Genel"),
    plain(" kanalına "),
    code("1:30"),
    plain(" yaz"),
  ]);
});

test("strangers stay text", () => {
  expect(pieces("<img src=x onerror=alert(1)>")).toEqual([plain("<img src=x onerror=alert(1)>")]);
  expect(pieces("\\*\\*a\\*\\* \\<b\\> \\[x\\]")).toEqual([plain("**a** <b> [x]")]);
  expect(pieces("**5 \\* 3 \\`x\\`**")).toEqual([bold("5 * 3 `x`")]);
});

test("signs without a partner stay", () => {
  expect(pieces("a ** b")).toEqual([plain("a ** b")]);
  expect(pieces("`a")).toEqual([plain("`a")]);
  expect(pieces("C:\\Tools\\")).toEqual([plain("C:\\Tools\\")]);
  expect(pieces("****")).toEqual([plain("****")]);
});

test("inside of code everything is as it is written", () => {
  expect(pieces("`**a** \\*`")).toEqual([code("**a** \\*")]);
});

test("nothing", () => expect(pieces("")).toEqual([]));

test("a name keeps its signs", () => {
  for (const name of ["**a** `b`", "a\\", "\\*", "***", "`"]) {
    expect(pieces(`**${escaped(name)}** x`)).toEqual([
      { text: name, bold: true, code: false },
      { text: " x", bold: false, code: false },
    ]);
  }
});
