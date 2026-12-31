import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { live } from "./live.svelte";
import { choiceOf, Field, inputOf, openSettings, optionsOf, peopleOf, settings } from "./settings.svelte";
import { json, playerOf } from "./testing";
import { dismiss, toasts } from "./toasts.svelte";
import type { SettingsView, Values } from "./types";

const VALUES = {
  leave_after: 5,
  leave_message: "Hoşça kal",
  log_days: 14,
  timezone: "Europe/Istanbul",
} as Values;
const viewOf = (values: Partial<Values> = {}) =>
  ({ values: { ...VALUES, ...values } }) as SettingsView;

interface Request {
  method: string;
  address: string;
  values: Partial<Values> | null;
  answer: (response: Response | Error) => Promise<void>;
}
let requests: Request[];
const changes = () => requests.filter((request) => request.method === "PATCH");
const reads = () => requests.filter((request) => request.method !== "PATCH");

beforeEach(async () => {
  vi.useFakeTimers();
  requests = [];
  vi.stubGlobal("fetch", (address: string, { method = "GET", body }: RequestInit) => {
    return new Promise<Response>((resolve, reject) => {
      const answer = async (response: Response | Error) => {
        if (response instanceof Error) reject(response);
        else resolve(response);
        await vi.advanceTimersByTimeAsync(0);
      };
      const values = body ? JSON.parse(body as string).values : null;
      requests.push({ method, address, values, answer });
    });
  });
  live.guild = "1";
  live.player = null;
  live.changes.settings++; // another state than that of the last test
  openSettings();
  await reads()[0]!.answer(json(viewOf()));
});
afterEach(() => {
  vi.runAllTimers();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  for (const toast of toasts.shown) dismiss(toast.id);
});

test("a change is seen at once, then told as saved for a moment", async () => {
  const field = new Field("1", "leave_after");
  expect(field.value).toBe(5);
  void field.set(9);
  expect([field.value, field.step]).toEqual([9, "saving"]);
  const [change] = changes();
  expect([change!.address, change!.values]).toEqual([
    "/api/guilds/1/settings",
    { leave_after: 9 },
  ]);
  await change!.answer(json({}));
  expect([field.value, field.step, field.failure]).toEqual([9, "saved", null]);
  expect(settings.answer!.values).toMatchObject({ leave_after: 9, log_days: 14 });
  await vi.advanceTimersByTimeAsync(5000);
  expect([field.value, field.step]).toEqual([9, null]);
});

test("a refused value goes, with the words of the server", async () => {
  const field = new Field("1", "leave_after");
  field.watch();
  void field.set(999);
  await changes()[0]!.answer(json({ error: "❌ Olmaz!" }, 400));
  expect([field.value, field.step, field.failure]).toEqual([5, null, "❌ Olmaz!"]);
  expect(toasts.shown).toEqual([]);
  void field.set(6);
  expect(field.failure).toBeNull();
});

test("a failure is told elsewhere if its row is gone", async () => {
  const field = new Field("1", "leave_after");
  field.watch()();
  void field.set(999);
  await changes()[0]!.answer(json({ error: "❌ Olmaz!" }, 400));
  expect(toasts.shown.map((toast) => toast.text)).toEqual(["❌ Olmaz!"]);
});

test("the last of quick changes wins, and they never overtake each other", async () => {
  const field = new Field("1", "leave_after");
  void field.set(1);
  void field.set(2);
  void field.set(3);
  expect(changes().length).toBe(1);
  await changes()[0]!.answer(json({}));
  expect(field.value).toBe(3);
  expect(changes().map((change) => change.values)).toEqual([{ leave_after: 1 }, { leave_after: 3 }]);
  await changes()[1]!.answer(json({}));
  expect([field.value, field.step]).toEqual([3, "saved"]);
});

test("back to the first value while the change is on its way", async () => {
  const field = new Field("1", "leave_after");
  void field.set(6);
  void field.set(5);
  await changes()[0]!.answer(json({}));
  expect(changes()[1]!.values).toEqual({ leave_after: 5 });
  await changes()[1]!.answer(json({}));
  expect(field.value).toBe(5);
});

test("if only the last change fails, the one before is there again", async () => {
  const field = new Field("1", "leave_after");
  field.watch();
  void field.set(6);
  void field.set(999);
  await changes()[0]!.answer(json({}));
  await changes()[1]!.answer(json({ error: "x" }, 400));
  expect([field.value, field.failure]).toEqual([6, "x"]);
});

test("an answer from before the change does not bring the old value back", async () => {
  const field = new Field("1", "leave_after");
  live.changes.settings++; // another setting, by somebody else
  openSettings();
  void field.set(9);
  await changes()[0]!.answer(json({}));
  await reads()[1]!.answer(json(viewOf()));
  expect(field.value).toBe(9);
  await reads()[2]!.answer(json(viewOf({ leave_after: 9, log_days: 30 })));
  expect(settings.answer!.values).toMatchObject({ leave_after: 9, log_days: 30 });
});

test("a newer change of somebody else is asked for if our answer comes after it", async () => {
  const field = new Field("1", "leave_after");
  void field.set(9);
  live.changes.settings++;
  openSettings();
  await reads()[1]!.answer(json(viewOf({ leave_after: 20 })));
  await changes()[0]!.answer(json({}));
  openSettings(); // the $effect of the page runs again
  expect(reads().length).toBe(3);
  await reads()[2]!.answer(json(viewOf({ leave_after: 20 })));
  expect(field.value).toBe(20);
});

test("changes of others are shown, and the page stays meanwhile", async () => {
  const field = new Field("1", "leave_after");
  live.changes.settings++;
  openSettings();
  expect(field.value).toBe(5);
  await reads()[1]!.answer(json(viewOf({ leave_after: 20 })));
  expect(field.value).toBe(20);
});

test("what did not change is not sent", async () => {
  const field = new Field("1", "leave_after");
  await field.set(5);
  expect(changes()).toEqual([]);
});

test("settings of the player are those that the player has", async () => {
  const field = new Field("1", "autoplay");
  expect(field.value).toBeNull();
  live.player = playerOf({ autoplay: false });
  expect(field.value).toBe(false);
  void field.set(true);
  await changes()[0]!.answer(json({}));
  expect(field.value).toBe(true); // the live state comes a little later
  live.player = playerOf({ autoplay: true });
  await vi.advanceTimersByTimeAsync(1000);
  expect(field.value).toBe(true);
  live.player = playerOf({ autoplay: false });
  expect(field.value).toBe(false);
});

test("a change goes to the server it was made for", async () => {
  const field = new Field("1", "leave_after");
  void field.set(9);
  live.guild = "2";
  openSettings();
  await reads()[1]!.answer(json(viewOf({ leave_after: 60 })));
  await changes()[0]!.answer(json({}));
  expect(changes()[0]!.address).toBe("/api/guilds/1/settings");
  expect(settings.answer!.values.leave_after).toBe(60);
});

test("what is no number goes as it is, the server says why not", () => {
  expect(inputOf(" 12 ", 5)).toBe(12);
  expect(inputOf("1,5", 5)).toBe("1,5");
  expect(inputOf("", 5)).toBe("");
  expect(inputOf("-1", 5)).toBe("-1");
  expect(inputOf(" UTC ", "x")).toBe("UTC");
});

test("a time that is not there to the end changes nothing", () => {
  expect(inputOf("", "21:00", true)).toBeNull();
  expect(inputOf("09:30", "21:00", true)).toBe("09:30");
});

test("what is chosen from a list goes as the kind of value that the setting has", () => {
  expect(choiceOf("0", 6)).toBe(0); // Monday
  expect(choiceOf("28", 1)).toBe(28);
  expect(choiceOf("123456789012345678", null)).toBe("123456789012345678"); // a channel
  expect(choiceOf("123456789012345678", "1")).toBe("123456789012345678");
  expect(choiceOf("", "1")).toBeNull();
});

test("channels tell why they cannot be chosen", () => {
  const channels = [
    { id: "1", name: "genel", writable: true, embeds: true },
    { id: "2", name: "sade", writable: true, embeds: false },
    { id: "3", name: "duyuru", writable: false, embeds: false },
  ];
  const plain = optionsOf(channels, "alert_channel", null, true);
  expect(plain.map(({ label, isOff }) => [label, isOff])).toEqual([
    ["#genel", false],
    ["#sade", false],
    ["#duyuru (bot buraya yazamıyor)", true],
  ]);
  const card = optionsOf(channels, "card_channel", "2", true);
  expect(card[1]).toEqual({ id: "2", label: "#sade (bot buraya kart gönderemiyor)", isOff: true });
  const recap = optionsOf(channels, "recap_channel", null, true);
  expect(recap[1]).toEqual({ id: "2", label: "#sade (bot buraya özet gönderemiyor)", isOff: true });
  expect(optionsOf(channels, "card_channel", "9", true)[0]).toEqual({
    id: "9",
    label: "Seçilen kanal artık yok",
    isOff: true,
  });
  expect(optionsOf([], "card_channel", "9", false)[0]!.label).toBe("Seçilen kanal şu an görünmüyor");
});

test("somebody who was chosen in Discord stays chosen", () => {
  const people = [{ id: "7", name: "Ali" }];
  expect(peopleOf(people, "7").length).toBe(1);
  expect(peopleOf(people, "8").map(({ id }) => id)).toEqual(["8", "7"]);
});

test("a change whose answer was lost is no failure once it is seen to be saved", async () => {
  const field = new Field("1", "leave_after");
  field.watch();
  void field.set(9);
  await changes()[0]!.answer(new TypeError("cut"));
  expect([field.value, field.failure !== null]).toEqual([5, true]);
  field.settle();
  expect(field.failure).not.toBeNull();
  live.changes.settings++;
  openSettings();
  await reads()[1]!.answer(json(viewOf({ leave_after: 9 })));
  field.settle(); // the $effect of its row
  expect([field.value, field.failure]).toEqual([9, null]);
});

test("if it is known to be saved before the request fails, nothing is told", async () => {
  const field = new Field("1", "leave_after");
  field.watch();
  void field.set(9);
  live.changes.settings++;
  openSettings();
  await reads()[1]!.answer(json(viewOf({ leave_after: 9 })));
  await changes()[0]!.answer(new TypeError("cut"));
  expect([field.value, field.failure]).toEqual([9, null]);
});

test("what the server itself says stays, whatever is saved", async () => {
  const field = new Field("1", "autoplay");
  field.watch();
  live.player = playerOf({ autoplay: false });
  void field.set(true);
  live.player = playerOf({ autoplay: true });
  await changes()[0]!.answer(json({ error: "⚠️ Şimdi geçerli ama kaydedilemedi" }, 400));
  field.settle();
  expect([field.value, field.failure]).toEqual([true, "⚠️ Şimdi geçerli ama kaydedilemedi"]);
});

test("a leave message that was not saved is kept, beside the saved one", async () => {
  for (const response of [json({ error: "❌ Çok uzun!" }, 400), new TypeError("cut")]) {
    const field = new Field("1", "leave_message");
    const leave = field.watch();
    void field.set("Uzun");
    expect(field.unsaved).toBeNull();
    await changes().at(-1)!.answer(response);
    expect([field.value, field.unsaved, field.step]).toEqual(["Hoşça kal", "Uzun", null]);
    leave(); // the page is left and opened again
    field.watch();
    expect([field.unsaved, field.failure !== null]).toEqual(["Uzun", true]);

    void field.set("Uzun"); // once more
    expect([field.unsaved, field.failure, field.step]).toEqual([null, null, "saving"]);
    await changes().at(-1)!.answer(json({ error: "x" }, 400));
    expect(field.unsaved).toBe("Uzun");
    field.restore();
    expect([field.value, field.unsaved, field.failure]).toEqual(["Hoşça kal", null, null]);
  }
});

test("a kept message goes when it is seen to be saved", async () => {
  const field = new Field("1", "leave_message");
  field.watch();
  void field.set("Yeni");
  await changes()[0]!.answer(new TypeError("cut"));
  live.changes.settings++;
  openSettings();
  await reads()[1]!.answer(json(viewOf({ leave_message: "Yeni" })));
  field.settle();
  expect([field.value, field.unsaved, field.failure]).toEqual(["Yeni", null, null]);
});

test("other settings do not keep what was refused", async () => {
  const field = new Field("1", "timezone");
  field.watch();
  void field.set("Mars");
  await changes()[0]!.answer(json({ error: "x" }, 400));
  expect([field.value, field.unsaved]).toEqual(["Europe/Istanbul", null]);
});
