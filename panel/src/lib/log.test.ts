import { expect, test } from "vitest";
import {
  addressOf,
  daysOf,
  filterIn,
  fits,
  kindsOf,
  leftOver,
  merge,
  NOT_IN_LOG,
  queryOf,
  TOPICS,
} from "./log";
import { eventOf, storedOf } from "./testing";

const ids = (entries: { id: number | null }[]) => entries.map(({ id }) => id);

// --- One list of what was stored and what comes live ---

test("what is stored and also came live is there once", () => {
  const stored = [storedOf(2, { ts: 20, message: "b" }), storedOf(1, { ts: 10, message: "a" })];
  const live = [eventOf({ ts: 20, message: "b" }), eventOf({ ts: 30, message: "c" })];
  const entries = merge(stored, live);
  expect(entries.map(({ message }) => message)).toEqual(["c", "b", "a"]);
  expect(ids(entries)).toEqual([null, 2, 1]);
});

test("the newest is first, whatever the order in which they came", () => {
  const live = [eventOf({ ts: 5 }), eventOf({ ts: 7 }), eventOf({ ts: 6 })];
  const entries = merge([storedOf(9, { ts: 4 }), storedOf(8, { ts: 8 })], live);
  expect(entries.map(({ ts }) => ts)).toEqual([8, 7, 6, 5, 4]);
});

test("at the same time the later one is first", () => {
  const live = [eventOf({ ts: 1, message: "c" }), eventOf({ ts: 1, message: "d" })];
  const stored = [storedOf(2, { ts: 1, message: "b" }), storedOf(1, { ts: 1, message: "a" })];
  expect(merge(stored, live).map(({ message }) => message)).toEqual(["d", "c", "b", "a"]);
});

test("a burst of equal events stays as many as it was", () => {
  const [one, two] = [storedOf(1, { ts: 1 }), storedOf(2, { ts: 1 })];
  expect(ids(merge([two, one], []))).toEqual([2, 1]);
  expect(ids(merge([two, one], [eventOf({ ts: 1 })]))).toEqual([2, 1]);
  expect(ids(merge([one], [eventOf({ ts: 1 }), eventOf({ ts: 1 })]))).toEqual([null, 1]);
  expect(leftOver([one], [eventOf({ ts: 1 }), eventOf({ ts: 1 })])).toHaveLength(1);
});

test("a row keeps its key when it is stored, and all keys differ", () => {
  const live = [eventOf({ ts: 1 }), eventOf({ ts: 1 }), eventOf({ ts: 2 })];
  const before = merge([], live).map(({ key }) => key);
  const stored = [storedOf(3, { ts: 2 }), storedOf(2, { ts: 1 }), storedOf(1, { ts: 1 })];
  expect(merge(stored, live).map(({ key }) => key)).toEqual(before);
  expect(new Set(before).size).toBe(3);
});

// --- The filter ---

const filterOf = (hash: string) => filterIn(new URLSearchParams(hash));

test("a filter comes from the address and goes back there", () => {
  expect(filterOf("")).toEqual({ level: "info", topic: null, q: "" });
  expect(filterOf("level=loud&topic=x&q=%20")).toEqual({ level: "info", topic: null, q: "" });
  const filter = filterOf("level=error&topic=voice&q=%26+koptu%20");
  expect(filter).toEqual({ level: "error", topic: "voice", q: "& koptu" });
  expect(addressOf(filter)).toEqual({ level: "error", topic: "voice", q: "& koptu" });
  expect(addressOf(filterOf("level=info"))).toEqual({});
});

test("one letter is no search yet", () => {
  expect(filterOf("q=a").q).toBe("");
  expect(filterOf("q=🎵").q).toBe("");
  expect(filterOf("q=ab").q).toBe("ab");
});

test("the server gets level, text and every kind of the topic", () => {
  const query = queryOf(filterOf("level=warning&topic=voice&q=a%26b"));
  expect(query.get("level")).toBe("warning");
  expect(query.get("q")).toBe("a&b");
  expect(query.getAll("kind")).toEqual(TOPICS.voice.kinds);
  expect(queryOf(filterOf("")).toString()).toBe("level=info");
});

test("live events have to fit too", () => {
  const event = eventOf({ level: "warning", kind: "voice_lost", message: "🔌 IŞIK Koptu, ßé" });
  const does = (hash: string) => fits(event, filterOf(hash));
  expect(["", "level=debug", "level=warning", "topic=voice"].map(does)).toEqual(Array(4).fill(true));
  expect(["level=error", "topic=play", "q=yok"].map(does)).toEqual([false, false, false]);
  // As fold() in eca_bot/core/texts.py.
  expect(["q=ışık", "q=isik", "q=ISIK", "q=İşık", "q=SSE"].map(does)).toEqual(Array(5).fill(true));
  expect(fits(eventOf({ level: "debug" }), filterOf(""))).toBe(false);
  expect(fits(eventOf({ level: "new" }), filterOf("level=error"))).toBe(true); // rather too much
});

// --- The topics ---

const sources = import.meta.glob<string>("../../../eca_bot/**/*.py", {
  query: "?raw",
  import: "default",
  eager: true,
});

test("every kind that the bot can emit has a topic", () => {
  const emitted = new Set<string>();
  const unnamed = new Set<string>();
  // emit("kind", ...), _emit(save, "kind", ...), _emit_for(item, "kind", ...).
  const calls = /(?<!def )\b_?emit(?:_for)?\(\s*((?:[\w.]+(?:\[\d\])?,\s*)?"(\w+)"|.*)/g;
  for (const [path, source] of Object.entries(sources)) {
    const text = path.endsWith("/health.py") ? source.replaceAll("self._tell(", "emit(") : source;
    for (const [, rest = "", kind] of text.matchAll(calls)) {
      if (kind !== undefined) emitted.add(kind);
      else unnamed.add(rest);
    }
  }
  // These only pass on a kind that one of the others has named. If there is a new one, look at
  // what it emits, and add that to TOPICS.
  expect([...unnamed].sort()).toEqual([
    "kind, message, guild_id=player.guild_id, op=item.id, track=track, **data)",
    "kind, message, level=level, guild_id=guild_id, recap=recap)",
    "kind, message, level=level, guild_id=self._guild_id, **data)",
    "kind, message, op=item.id, track=item.track, **data)",
    'news["kind"], news["text"], level=news["level"], **news["data"])',
  ]);
  const known = Object.values(TOPICS).flatMap(({ kinds }) => kinds);
  expect([...known, ...NOT_IN_LOG].sort()).toEqual([...emitted].sort());
});

test("a kind of a newer bot is there without a topic only, as the server gives it", () => {
  const event = eventOf({ kind: "something_new" });
  expect(fits(event, filterOf(""))).toBe(true);
  for (const topic of Object.keys(TOPICS)) {
    expect(fits(event, filterOf(`topic=${topic}`))).toBe(false);
  }
  expect(kindsOf(null)).toEqual([]);
});

// --- Days ---

test("the days come with their events", () => {
  const at = (day: number, hour: number) => new Date(2026, 11, day, hour).getTime() / 1000;
  const entries = merge(
    [],
    [at(24, 9), at(26, 23), at(27, 1), at(27, 2)].map((ts) => eventOf({ ts })),
  );
  const days = daysOf(entries, new Date(2026, 11, 27, 12).getTime());
  expect(days.map(({ day, entries }) => [day, entries.length])).toEqual([
    ["bugün", 2],
    ["dün", 1],
    ["24 Ara", 1],
  ]);
});
