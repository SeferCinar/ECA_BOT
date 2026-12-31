import { expect, test } from "vitest";
import { landing } from "./focus";

/** As much of an element as is asked for. */
class Fake {
  links: Fake[] = [];
  constructor(
    readonly name: string, // as in a selector: "form", "dialog[open]"
    readonly parent: Fake | null = null,
    readonly href = "",
  ) {}
  closest(selector: string): Fake | null {
    if (selector.split(", ").includes(this.name)) return this;
    return this.parent?.closest(selector) ?? null;
  }
  querySelectorAll = () => this.links;
  getAttribute = () => this.href;
}

const body = new Fake("body");
const main = new Fake("main", body);
const link = new Fake("a", main, "#/playlist?name=a%22b");
main.links = [new Fake("a", main, "#/logs"), link];
const land = (active: Fake | null, href: string | null = null) =>
  landing(active as unknown as Element, main as unknown as HTMLElement, href) as unknown;

test("a new page gets the focus", () => {
  expect(land(body)).toBe(main);
  expect(land(null)).toBe(main);
  expect(land(new Fake("a", new Fake("nav", body)))).toBe(main);
  expect(land(main)).toBe(main); // it is told again
});

test("back leads to the link that led away, if it is still there", () => {
  expect(land(body, link.href)).toBe(link);
  expect(land(body, "#/playlist?name=gone")).toBe(main);
});

test("whoever types, is in a dialog or was led somewhere by the page stays there", () => {
  expect(land(new Fake("input", new Fake("form", body)), link.href)).toBeNull();
  expect(land(new Fake("button", new Fake("dialog[open]", body)))).toBeNull();
  expect(land(new Fake("h2", main))).toBeNull();
  expect(land(new Fake("button", new Fake("dialog", body)))).toBe(main); // it is closed
});
