import { beforeEach, expect, test, vi } from "vitest";
import type { Move } from "./order";
import { Sorting } from "./sorting.svelte";

const itemsOf = (ids: string) => [...ids].map((id) => ({ id, title: `Şarkı ${id}` }));

let list = itemsOf("abc");
let agree: (isDone: boolean) => void;
const send = vi.fn((_move: Move) => new Promise<boolean>((resolve) => (agree = resolve)));
const sorting = () => new Sorting({ list: () => list, titleOf: (item) => item.title, send });
const shown = (sorting: { shown: { id: string }[] }) => sorting.shown.map((item) => item.id).join("");

beforeEach(() => {
  list = itemsOf("abc");
  send.mockClear();
});

test("a drop is seen at once, told, and sent once", () => {
  const sorted = sorting();
  sorted.drag.options.onlift();
  sorted.drag.options.ondrop(2, 0);
  expect(shown(sorted)).toBe("cab");
  expect(sorted.told).toBe("Şarkı c: 1. sırada");
  expect(send.mock.calls).toEqual([[{ id: "c", before: "a" }]]);
});

test("a refused move goes back", async () => {
  const sorted = sorting();
  sorted.move({ id: "c", before: "a" });
  agree(false);
  await vi.waitFor(() => expect(shown(sorted)).toBe("abc"));
});

test("while a row is dragged the list stays, whatever others do", () => {
  const sorted = sorting();
  sorted.drag.options.onlift();
  list = itemsOf("xacb");
  expect(shown(sorted)).toBe("abc");
  sorted.drag.options.ondrop(0, 1); // behind b, in front of c
  expect(send.mock.calls).toEqual([[{ id: "a", before: "c" }]]);
});

test("a row that is put back sends nothing", () => {
  const sorted = sorting();
  sorted.drag.options.onlift();
  sorted.drag.options.ondrop(1, 1);
  expect(send).not.toHaveBeenCalled();
});

test("the steps of the menu count when one is chosen", () => {
  const sorted = sorting();
  const entries = sorted.steps("b");
  expect(entries.map((entry) => entry.disabled)).toEqual([false, false, false]);
  expect(sorted.steps("a").map((entry) => entry.disabled)).toEqual([true, true, false]);
  list = itemsOf("bac"); // meanwhile
  entries[1]!.onselect();
  expect(send).not.toHaveBeenCalled(); // it is the first one already
  entries[2]!.onselect();
  expect(send.mock.calls).toEqual([[{ id: "b", before: "c" }]]);
});

test("the focus goes to the menu of the row beside the one that is taken away", () => {
  const focused: string[] = [];
  const row = (id: string) => ({
    querySelector: (selector: string) => ({
      focus: () => focused.push(`${id} ${selector.includes("haspopup") ? "menu" : "song"}`),
    }),
  });
  const sorted = sorting();
  sorted.element = { children: [row("a"), row("b"), row("c")] } as unknown as HTMLElement;
  sorted.leave("b");
  sorted.leave("c");
  expect(focused).toEqual(["c menu", "b menu"]);
});
