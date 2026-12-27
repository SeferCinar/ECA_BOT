import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { pressOnce, swallowClick } from "./press";

let page: EventTarget;
let clicks: number;

beforeEach(() => {
  vi.useFakeTimers();
  page = new EventTarget();
  clicks = 0;
});
afterEach(() => void vi.useRealTimers());

const send = (type: string, detail = 1) => {
  const event = Object.assign(new Event(type, { cancelable: true }), { detail });
  page.dispatchEvent(event);
  return event;
};

/** As in the page: the press closes a menu, whatever is under the pointer listens too. */
function press() {
  send("pointerdown");
  swallowClick(page);
  page.addEventListener("click", () => clicks++);
}

test("the click of the press is swallowed, the next one is not", () => {
  press();
  send("pointerup");
  expect(send("click").defaultPrevented).toBe(true); // a link is not followed either
  expect(clicks).toBe(0);
  send("pointerdown");
  send("pointerup");
  send("click");
  expect(clicks).toBe(1);
});

test("the click of a finger comes a little later, and a press can take long", () => {
  press();
  vi.advanceTimersByTime(5000);
  send("pointerup");
  vi.advanceTimersByTime(300);
  send("click");
  expect(clicks).toBe(0);
});

test("a press without a click leaves the next one alone", () => {
  press();
  send("pointerup"); // elsewhere
  send("pointerdown");
  send("pointerup");
  send("click");
  expect(clicks).toBe(1);
});

test("a press that became a scroll leaves the next click alone", () => {
  press();
  send("pointercancel");
  send("click");
  expect(clicks).toBe(1);
});

test("long after the press a click without one counts", () => {
  press();
  send("pointerup");
  vi.advanceTimersByTime(1000);
  send("click"); // for example by a screen reader
  expect(clicks).toBe(1);
});

test("a key is no click of the press", () => {
  press();
  send("click", 0);
  expect(clicks).toBe(1);
});

test("holding Enter presses once", () => {
  const down = (key: string, repeat: boolean, tagName = "BUTTON") => {
    const event = { key, repeat, target: { tagName }, preventDefault: vi.fn() };
    pressOnce(event as unknown as KeyboardEvent);
    return event.preventDefault.mock.calls.length > 0;
  };
  expect(down("Enter", false)).toBe(false);
  expect(down("Enter", true)).toBe(true);
  expect(down("ArrowDown", true)).toBe(false);
  expect(down("Enter", true, "TEXTAREA")).toBe(false);
});
