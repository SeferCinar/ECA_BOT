import { beforeEach, expect, test, vi } from "vitest";
import { live } from "./live.svelte";
import { isGoing, openRecap, recap, sendRecap } from "./recaps.svelte";
import { json } from "./testing";
import { dismiss, toasts } from "./toasts.svelte";

const settle = () => new Promise((resolve) => setTimeout(resolve));
let answer: () => Response;
const fetch = vi.fn(async (_address: string, _options: RequestInit) => answer());

beforeEach(() => {
  vi.stubGlobal("fetch", fetch);
  fetch.mockClear();
  live.guild = "1";
  answer = () => json({});
  for (const toast of toasts.shown) dismiss(toast.id);
  return () => vi.unstubAllGlobals();
});

test("a recap is sent once, however often the button is pressed", async () => {
  const sending = sendRecap("weekly");
  expect([isGoing("weekly"), isGoing("monthly")]).toEqual([true, false]);
  expect(await sendRecap("weekly")).toBe(false);
  expect(await sending).toBe(true);
  expect(isGoing("weekly")).toBe(false);
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch.mock.calls[0]![0]).toBe("/api/guilds/1/recaps/send");
  expect(fetch.mock.calls[0]![1].body).toBe('{"kind":"weekly"}');
  expect(toasts.shown.map((toast) => toast.text)).toEqual(["Haftalık özet gönderildi."]);
});

test("what is wrong is told, and it can be sent again", async () => {
  answer = () => json({ error: "Kanal yok" }, 400);
  expect(await sendRecap("monthly")).toBe(false);
  expect(toasts.shown[0]).toMatchObject({ text: "Kanal yok", isError: true });
  answer = () => json({});
  expect(await sendRecap("monthly")).toBe(true);
  expect(toasts.shown.at(-1)!.text).toBe("Aylık özet gönderildi.");
});

test("each look at a recap asks for a new one", async () => {
  answer = () => json({ recap: null });
  openRecap("weekly");
  await settle();
  expect(recap.answer).toEqual({ recap: null });
  openRecap("weekly");
  expect(recap.isOpen).toBe(true);
  await settle();
  expect(fetch.mock.calls.map(([address]) => address)).toEqual(
    Array(2).fill("/api/guilds/1/recaps?kind=weekly"),
  );
});
