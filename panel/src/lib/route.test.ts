import { afterEach, expect, test, vi } from "vitest";
import { go, hrefOf, parse, rename, route } from "./route.svelte";
import { stubHistory } from "./testing";

afterEach(() => void vi.unstubAllGlobals());

test("the address names the page", () => {
  expect(parse("#/logs").page).toBe("logs");
  expect(parse("").page).toBe("play");
  expect(parse("#/").page).toBe("play");
  expect(parse("#/nothing").page).toBe("play");
  expect(parse("#/toString").page).toBe("play");
});

test("names of lists survive the address", () => {
  for (const name of ["a/b%2F?#<b>🎵", "50/50 & %100=x+y", " "]) {
    const route = parse(hrefOf("playlist", { name }));
    expect(route.page).toBe("playlist");
    expect(route.query.get("name")).toBe(name);
  }
  expect(parse("#/playlist?name=%E0%A4%A").page).toBe("playlist"); // broken by hand
});

test("going somewhere shows it at once, as a new entry or instead of this one", () => {
  const entries: { state: unknown; hash: string }[] = [{ state: null, hash: "" }];
  const location = {
    get hash() {
      return entries.at(-1)!.hash;
    },
  };
  const history = {
    get state() {
      return entries.at(-1)!.state;
    },
    pushState: (state: unknown, _: string, hash: string) => entries.push({ state, hash }),
    replaceState: (state: unknown, _: string, hash = location.hash) =>
      entries.splice(-1, 1, { state, hash }),
  };
  vi.stubGlobal("location", location);
  vi.stubGlobal("history", history);

  go(hrefOf("explore", { q: "tar" }));
  expect(route.page).toBe("explore");
  const { entry } = route;
  go(hrefOf("explore", { q: "tarkan" }), true);
  expect(route.query.get("q")).toBe("tarkan");
  expect(route.entry).toBe(entry);
  expect(entries).toHaveLength(2);

  go(hrefOf("collection", { ref: "PL" }));
  expect(route.entry).not.toBe(entry);
  expect(entries).toHaveLength(3);
});

test("another name of the open page is neither a step nor a visit", () => {
  stubHistory();
  go(hrefOf("playlist", { name: "Yol" }));
  const { entry, visit } = route;
  rename(hrefOf("playlist", { name: "Yaz" }));
  expect(route.query.get("name")).toBe("Yaz");
  expect([route.entry, route.visit]).toEqual([entry, visit]);
  go(hrefOf("playlist", { name: "Kış" }), true);
  expect(route.visit).toBeGreaterThan(visit);
});
