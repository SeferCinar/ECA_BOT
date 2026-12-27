import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { kindOf, listIn, Pause, Typing } from "./input";

// The same examples as in tests/test_links.py: the panel has to see in a text what the bot sees.
const V = "dQw4w9WgXcQ";

test.each([
  `https://youtu.be/${V}?si=abc`,
  `https://www.youtube.com/shorts/${V}`,
  `https://m.youtube.com/watch?feature=x&v=${V}`,
  `https://music.youtube.com/watch?v=${V}&list=RDAMVM${V}`,
  "https://soundcloud.com/a/b",
  `http://youtube.com/watch?v=${V}`,
  `HTTPS://WWW.YouTube.com/watch?v=${V}`,
  `https://youtube.com/live/${V}?si=abc`,
  `https://www.youtube-nocookie.com/embed/${V}`,
  `https://youtube-nocookie.com/embed/${V}/`,
  `youtu.be/${V}`,
  `www.youtube.com/watch?v=${V}`,
  ` <https://youtu.be/${V}> `,
  `https://youtu.be/${V}?list=PLabc`,
  // Without a usable id of YouTube: the bot tries them like any other page.
  `https://evil-youtube.com/watch?v=${V}`,
  `https://youtube.com.evil.test/watch?v=${V}`,
  `https://youtube.com@evil.test/playlist?list=PLabc`,
  "https://www.youtube.com/",
  "https://www.youtube.com/watch?v=short",
  "https://www.youtube.com/watch?v=short&list=RDabc",
  `https://youtu.be/${V}x`,
  "https://youtu.be/",
  "https://www.youtube.com/playlist",
  "https://www.youtube.com/playlist?list=a%20b",
  "https://music.youtube.com/browse/",
  "https://www.youtube.com/@somechannel",
  "youtube.com/@x",
])("a link to a song: %s", (text) => {
  expect(kindOf(text)).toBe("song-link");
  expect(listIn(text)).toBeNull();
});

test.each([
  ["https://music.youtube.com/playlist?list=PLabc_123", "PLabc_123"],
  ["https://music.youtube.com/browse/MPREb_abc", "MPREb_abc"],
  ["https://www.youtube.com/playlist?list=PLabc", "PLabc"],
  ["https://www.youtube.com/watch?list=PLabc", "PLabc"],
  ["https://www.youtube.com/watch?v=&list=PLabc", "PLabc"],
  [" <music.youtube.com/playlist?list=PLabc&si=x> ", "PLabc"],
])("a link to a list: %s", (text, ref) => {
  expect(kindOf(text)).toBe("list-link");
  expect(listIn(text)).toBe(ref);
});

test.each([
  "",
  "  eminem lose yourself ",
  "ftp://youtu.be/x",
  "file:///etc/passwd",
  `evil-youtube.com/watch?v=${V}`,
  "http://[broken",
  "https://",
  "https:///x",
  "https:x",
  "http:// x",
  `https://youtu.be/${V} great song`,
  "<3 song>",
  "AC/DC thunderstruck",
])("everything else is text: %s", (text) => {
  expect(kindOf(text)).toBe("text");
  expect(listIn(text)).toBeNull();
});

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

/** What is searched if these texts are in the box, one key after the other. */
function typed(...texts: string[]): string[] {
  const searched: string[] = [];
  const typing = new Typing((text) => searched.push(text));
  for (const text of texts) {
    typing.typed(text);
    vi.advanceTimersByTime(399);
  }
  vi.advanceTimersByTime(1);
  return searched;
}

test("typing searches once, after a pause", () => {
  expect(typed("ta", "tar", "tark", " tarkan ")).toEqual(["tarkan"]);
});

test("one character, nothing and links are not searched by themselves", () => {
  expect(typed("t")).toEqual([]);
  expect(typed("🎵")).toEqual([]);
  expect(typed("tarkan", "  ")).toEqual([]);
  expect(typed(`https://youtu.be/${V}`)).toEqual([]);
  expect(typed("https://music.youtube.com/playlist?list=PLabc")).toEqual([]);
  // Links that are not finished yet.
  expect(typed("https:/")).toEqual([]);
  expect(typed("www.you")).toEqual([]);
});

test("what was typed is not searched any more after stop", () => {
  const search = vi.fn();
  const typing = new Typing(search);
  typing.typed("tarkan");
  typing.stop();
  vi.advanceTimersByTime(1000);
  expect(search).not.toHaveBeenCalled();
  typing.typed("tarkan k"); // somebody goes on
  vi.advanceTimersByTime(400);
  expect(search.mock.calls).toEqual([["tarkan k"]]);
});

test("a field that filters waits for a pause, and also takes one letter or nothing", () => {
  vi.useFakeTimers();
  const find = vi.fn();
  const pause = new Pause(find);
  pause.typed("a");
  vi.advanceTimersByTime(300);
  pause.typed("ab ");
  vi.advanceTimersByTime(300);
  expect(find).not.toHaveBeenCalled();
  vi.advanceTimersByTime(100);
  pause.typed("");
  vi.advanceTimersByTime(400);
  pause.typed("x");
  pause.stop();
  vi.advanceTimersByTime(400);
  expect(find.mock.calls).toEqual([["ab"], [""]]);
  vi.useRealTimers();
});
