import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Live } from "./live.svelte";
import { html, itemOf, json, playerOf, redirect } from "./testing";
import type { Bootstrap, Message } from "./types";

class FakeSocket {
  static all: FakeSocket[] = [];
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  closed = false;

  constructor(readonly url: string) {
    FakeSocket.all.push(this);
  }
  close() {
    this.closed = true;
  }
  receive(message: Message | { type: string }) {
    this.onmessage?.({ data: JSON.stringify(message) });
  }
  drop() {
    this.closed = true;
    this.onclose?.();
  }
}

const HOME = { id: "1234567890123456789", name: "Ev", icon: "" };
const OTHER = { id: "9876543210987654321", name: "Diğer", icon: "" };
const HELLO = { type: "hello", build: "one", now: 0 } as const;

const bootOf = (changes: Partial<Bootstrap> = {}): Bootstrap => ({
  build: "one",
  connected: true,
  guilds: [HOME],
  filters: [],
  loops: ["off", "song", "queue"],
  max_volume: 100,
  max_upload: 1024,
  version: "2",
  started_at: 0,
  max_crossfade: 12,
  ...changes,
});

let live: Live;
let answer: () => Response | Promise<Response>;
const fetch = vi.fn(async (_address: string) => answer());
const page = Object.assign(new EventTarget(), { hidden: false });

const socket = () => FakeSocket.all.at(-1)!;
const pass = (seconds: number) => vi.advanceTimersByTimeAsync(seconds * 1000);

/** Open a panel, up to the first `hello` and what is asked after it. */
async function open(boot = bootOf()) {
  answer = () => json(boot);
  live.start();
  await pass(0);
  socket().receive(HELLO);
  await pass(0);
}

beforeEach(() => {
  vi.useFakeTimers();
  fetch.mockClear();
  FakeSocket.all = [];
  page.hidden = false;
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("WebSocket", FakeSocket);
  vi.stubGlobal("location", { protocol: "https:", host: "panel.example" });
  vi.stubGlobal("document", page);
  vi.stubGlobal("window", new EventTarget());
  sessionStorage.clear();
  live = new Live();
});

afterEach(() => {
  live.stop();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

test("connects to the only guild", async () => {
  answer = () => json(bootOf());
  live.start();
  expect(live.status).toBe("connecting");
  await pass(0);
  expect(socket().url).toBe(`wss://panel.example/api/live?guild=${HOME.id}`);
  socket().receive(HELLO);
  expect(live.status).toBe("open");
  expect(live.path("/play")).toBe(`/guilds/${HOME.id}/play`);
});

test("replaces state and keeps 500 events", async () => {
  await open();
  socket().receive({ type: "player", ...playerOf({ volume: 10 }) });
  socket().receive({ type: "player", ...playerOf({ volume: 20 }) });
  socket().receive({ type: "queue", items: [itemOf("a"), itemOf("b")] });
  socket().receive({ type: "queue", items: [itemOf("b")] });
  expect(live.player?.volume).toBe(20);
  expect(live.receivedAt).toBe(Date.now());
  await pass(1);
  socket().receive({ type: "jobs", running: [], saving: [], last_error: null });
  expect(live.jobsAt).toBe(Date.now());
  expect(live.queue?.map((item) => item.id)).toEqual(["b"]);

  for (let number = 0; number < 510; number++) {
    const event = { ts: number, level: "info", kind: "x", op: null, message: "", data: {} };
    socket().receive({ type: "event", ...event });
  }
  expect(live.events).toHaveLength(500);
  expect(live.events[0]?.ts).toBe(10);
  expect(live.events.at(-1)?.ts).toBe(509);
});

test("knows by how much the clock of the bot is ahead", async () => {
  await open();
  socket().receive({ ...HELLO, now: Date.now() / 1000 + 90 });
  expect(live.ahead).toBeCloseTo(90_000, 0);
  await pass(5);
  socket().receive({ type: "queue", items: [] });
  expect(live.ahead).toBeCloseTo(90_000, 0);
});

test("another guild has other events, also for a page that was left before", async () => {
  await open(bootOf({ guilds: [HOME, OTHER] }));
  const { events } = live.changes;
  live.choose(OTHER.id);
  live.choose(HOME.id);
  expect(live.changes.events).toBe(events + 2);
});

test("a message it does not know yet is no problem", async () => {
  await open();
  socket().receive({ type: "weather" });
  expect(live.status).toBe("open");
});

test("a login page means expired", async () => {
  await open();
  answer = redirect;
  socket().drop();
  expect(live.status).toBe("lost");
  await pass(1);
  expect(live.status).toBe("expired");
  const asked = fetch.mock.calls.length;
  await pass(120);
  window.dispatchEvent(new Event("online"));
  await pass(1);
  expect(fetch.mock.calls.length).toBe(asked);
  expect(FakeSocket.all).toHaveLength(1);
});

test("an expired session is also noticed by any other request", async () => {
  await open();
  const { send } = await import("./api");
  answer = redirect;
  await send("/x").catch(() => {});
  expect(live.status).toBe("expired");
  expect(socket().closed).toBe(true);
});

test("a redeploy is no expired session", async () => {
  await open();
  answer = () => html(502);
  socket().drop();
  await pass(1);
  expect(live.status).toBe("lost");
  await pass(2);
  expect(live.status).toBe("lost");
  answer = () => json(bootOf());
  await pass(5);
  socket().receive(HELLO);
  await pass(0);
  expect(live.status).toBe("open");
  expect(FakeSocket.all).toHaveLength(2);
});

test("waits 1, 2, 5 and then always 10 seconds", async () => {
  await open();
  await pass(60); // it held for a while, so the first pause is short again
  answer = () => html(502);
  const before = fetch.mock.calls.length;
  socket().drop();
  const asked: number[] = [];
  for (let second = 1; second <= 38; second++) {
    const count = fetch.mock.calls.length;
    await pass(1);
    if (fetch.mock.calls.length > count) asked.push(second);
  }
  expect(asked).toEqual([1, 3, 8, 18, 28, 38]);
  expect(fetch.mock.calls.length).toBe(before + 6);
});

test("a connection that breaks at once is not tried again without pause", async () => {
  await open();
  for (let round = 0; round < 4; round++) {
    socket().drop();
    await pass(10);
    socket().receive(HELLO);
    await pass(0);
  }
  socket().drop();
  const count = FakeSocket.all.length;
  await pass(9);
  expect(FakeSocket.all).toHaveLength(count);
});

test("another build is outdated", async () => {
  await open();
  expect(live.outdated).toBe(false);
  answer = () => json(bootOf({ build: "two" }));
  socket().drop();
  await pass(1);
  socket().receive({ ...HELLO, build: "two" });
  expect(live.outdated).toBe(true);
  expect(live.status).toBe("open");
});

test("a panel opened before Discord was ready fills itself", async () => {
  await open(bootOf({ connected: false, guilds: [] }));
  expect(socket().url).toMatch(/guild=0$/);
  expect(live.guild).toBe("0");
  expect(live.discord).toBe(false);

  answer = () => json(bootOf());
  socket().receive({ type: "changed", what: "guilds" });
  await pass(0);
  expect(live.guild).toBe(HOME.id);
  expect(socket().url).toMatch(new RegExp(`guild=${HOME.id}$`));
  expect(FakeSocket.all[0]?.closed).toBe(true);
});

test("asks for the guilds again after every hello", async () => {
  answer = () => json(bootOf({ connected: false, guilds: [] }));
  live.start();
  await pass(0);
  answer = () => json(bootOf()); // Discord got ready in between
  socket().receive(HELLO);
  await pass(0);
  expect(live.guild).toBe(HOME.id);
});

test("live state wins over an answer that was on its way", async () => {
  await open();
  let respond = (_: Response) => {};
  answer = () => new Promise((resolve) => (respond = resolve));
  socket().receive({ type: "changed", what: "guilds" });
  socket().receive({ type: "voice", connected: false, channel: null, channels: [] });
  respond(json(bootOf({ connected: true })));
  await pass(0);
  expect(live.discord).toBe(false);
});

test("of two answers the one asked for last counts", async () => {
  await open();
  const waiting: ((response: Response) => void)[] = [];
  answer = () => new Promise((resolve) => waiting.push(resolve));
  socket().receive({ type: "changed", what: "guilds" });
  socket().receive({ type: "changed", what: "guilds" });
  waiting[1]?.(json(bootOf({ guilds: [HOME, OTHER] })));
  await pass(0);
  waiting[0]?.(json(bootOf({ guilds: [HOME] })));
  await pass(0);
  expect(live.boot?.guilds).toHaveLength(2);
});

test("another guild", async () => {
  await open(bootOf({ guilds: [HOME, OTHER] }));
  socket().receive({ type: "player", ...playerOf() });
  live.choose(OTHER.id);
  expect(live.player).toBeNull();
  expect(socket().url).toMatch(new RegExp(`guild=${OTHER.id}$`));
  expect(live.status).toBe("open"); // no alarm for that

  live.stop();
  live = new Live(); // the page was loaded again
  await open(bootOf({ guilds: [HOME, OTHER] }));
  expect(live.guild).toBe(OTHER.id);
});

test("pages hear what they have to ask for again", async () => {
  await open();
  const before = { ...live.changes };
  socket().receive({ type: "changed", what: "playlists" });
  expect(live.changes).toEqual({ ...before, playlists: before.playlists + 1 });

  socket().drop(); // whatever changed now was not told
  await pass(1);
  socket().receive(HELLO);
  expect(live.changes.settings).toBeGreaterThan(before.settings);
  expect(live.changes.events).toBeGreaterThan(before.events);
});

test("a connection that went silent is replaced", async () => {
  await open();
  socket().receive({ type: "player", ...playerOf() });
  await pass(29); // while a song plays the server says something every 10 s
  expect(FakeSocket.all).toHaveLength(1);
  await pass(2);
  expect(FakeSocket.all).toHaveLength(2);
  expect(live.status).toBe("open");
  await pass(10); // nor does this one get an answer
  expect(live.status).toBe("lost");
});

test("silence is normal while nothing plays", async () => {
  await open();
  socket().receive({ type: "player", ...playerOf({ state: "paused" }) });
  await pass(600);
  expect(FakeSocket.all).toHaveLength(1);
});

test("after a long sleep it connects anew", async () => {
  await open();
  document.dispatchEvent(new Event("visibilitychange"));
  expect(FakeSocket.all).toHaveLength(1);
  await pass(600);
  page.hidden = true;
  document.dispatchEvent(new Event("visibilitychange"));
  expect(FakeSocket.all).toHaveLength(1);
  page.hidden = false;
  document.dispatchEvent(new Event("visibilitychange"));
  expect(FakeSocket.all).toHaveLength(2);
});

test("does not wait for the pause when the network is back", async () => {
  await open();
  answer = () => html(502);
  socket().drop();
  await pass(12);
  answer = () => json(bootOf());
  window.dispatchEvent(new Event("online"));
  await pass(0);
  expect(FakeSocket.all).toHaveLength(2);
});

test("pages of a guild that was just chosen are not told to load again", async () => {
  await open(bootOf({ guilds: [HOME, OTHER] }));
  const before = { ...live.changes };
  live.choose(OTHER.id);
  socket().receive(HELLO);
  await pass(0);
  expect(live.changes).toEqual({ ...before, events: before.events + 1 }); // by the choice alone

  live.choose(HOME.id);
  socket().drop(); // what the page asked for meanwhile may have failed
  await pass(1);
  socket().receive(HELLO);
  expect(live.changes.playlists).toBe(before.playlists + 1);
});

test("a guild chosen without a connection is loaded again with the next one", async () => {
  await open(bootOf({ guilds: [HOME, OTHER] }));
  const before = { ...live.changes };
  socket().drop();
  live.choose(OTHER.id);
  await pass(1);
  socket().receive(HELLO);
  expect(live.changes.playlists).toBe(before.playlists + 1);
});

test("an answer that fails does not cost a connection that works", async () => {
  await open();
  answer = () => html(502);
  socket().receive({ type: "changed", what: "guilds" });
  await pass(0);
  expect(live.status).toBe("open");
  await pass(1); // asks again after 1, 2, 5... seconds
  expect(live.status).toBe("open");
  answer = () => json(bootOf({ guilds: [HOME, OTHER] }));
  await pass(2);
  expect(live.boot?.guilds).toHaveLength(2);
  expect(FakeSocket.all).toHaveLength(1);
  const asked = fetch.mock.calls.length;
  await pass(60);
  expect(fetch.mock.calls.length).toBe(asked);
});

test("a login page after such a failure still means expired", async () => {
  await open();
  answer = () => html(502);
  socket().receive({ type: "changed", what: "guilds" });
  await pass(0);
  answer = redirect;
  await pass(1);
  expect(live.status).toBe("expired");
  expect(socket().closed).toBe(true);
});

test("an answer that fails after the connection is lost changes no pause", async () => {
  await open();
  let respond = (_: Response) => {};
  answer = () => new Promise((resolve) => (respond = resolve));
  socket().receive({ type: "changed", what: "guilds" });
  socket().drop();
  respond(html(502));
  answer = () => json(bootOf());
  await pass(1);
  expect(FakeSocket.all).toHaveLength(2);
});
