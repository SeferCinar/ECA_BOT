import { expect, test } from "vitest";
import { hrefOf, parse } from "./route.svelte";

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
