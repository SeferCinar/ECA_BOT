// Songs and answers for the tests.

import { vi } from "vitest";
import type { Item, LiveEvent, PlayerView, Stored } from "./types";

export function itemOf(id: string, duration: number | null = 200): Item {
  const track = {
    key: `yt:${id}`,
    title: `Şarkı ${id}`,
    artist: "Biri",
    duration,
    thumbnail: "",
    link: "",
    source: "youtube",
  };
  return { id, track, requester: "tost", autoplay: false };
}

export function playerOf(changes: Partial<PlayerView> = {}): PlayerView {
  return {
    state: "playing",
    current: itemOf("now"),
    position: 0,
    rate: 1,
    volume: 50,
    loop: "off",
    filter: null,
    crossfade: 0,
    normalize: true,
    autoplay: false,
    connected: true,
    waiting: 0,
    ...changes,
  };
}

export function eventOf(changes: Partial<LiveEvent> = {}): LiveEvent {
  return { ts: 0, level: "info", kind: "track_started", op: null, message: "", data: {}, ...changes };
}

export function storedOf(id: number, changes: Partial<LiveEvent> = {}): Stored {
  return { id, ...eventOf(changes) };
}

export function json(body: unknown, status = 200): Response {
  return Response.json(body, { status });
}

export function html(status: number): Response {
  return new Response("<html>", { status, headers: { "Content-Type": "text/html" } });
}

/** What fetch gives for a redirect that it was told not to follow. */
export function redirect(): Response {
  const response = Response.error();
  Object.defineProperty(response, "type", { value: "opaqueredirect" });
  return response;
}

/** The address and the history of the browser, of which only the current step is kept. */
export function stubHistory(): void {
  let state: unknown = null;
  const location = { hash: "" };
  vi.stubGlobal("location", location);
  vi.stubGlobal("history", {
    get state() {
      return state;
    },
    pushState: (next: unknown, _: string, hash: string) => {
      state = next;
      location.hash = hash;
    },
    replaceState: (next: unknown, _: string, hash = location.hash) => {
      state = next;
      location.hash = hash;
    },
  });
}
