import { afterEach, expect, test, vi } from "vitest";
import { ApiError, get, onExpired, send, SessionExpired } from "./api";
import { html, json, redirect } from "./testing";

const answers = (response: Response | Error) => {
  const fetch = vi.fn(async (_address: string, _options: RequestInit) => {
    if (response instanceof Error) throw response;
    return response;
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
};

afterEach(() => {
  vi.unstubAllGlobals();
  onExpired(() => {});
});

test("errors carry the text of the server", async () => {
  answers(json({ error: "❌ Kuyruk boş!" }, 400));
  const error = await send("/x").catch((error: unknown) => error);
  expect(error).toBeInstanceOf(ApiError);
  expect(error).toHaveProperty("message", "❌ Kuyruk boş!");
});

test("without an answer the bot cannot be reached", async () => {
  answers(new TypeError("Failed to fetch"));
  await expect(get("/x")).rejects.toThrow(/^Bota ulaşılamıyor/);
});

test("the page of a proxy is no session that ended", async () => {
  for (const response of [html(502), html(404), html(200)]) {
    answers(response);
    const error = await get("/x").catch((error: unknown) => error);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toHaveProperty("message", expect.stringMatching(/^Bota ulaşılamıyor/));
  }
});

test("a login page means expired, and is told", async () => {
  for (const response of [redirect(), html(401), html(403)]) {
    const told = vi.fn();
    onExpired(told);
    answers(response);
    await expect(get("/x")).rejects.toBeInstanceOf(SessionExpired);
    expect(told).toHaveBeenCalledOnce();
  }
});

test("a refusal of the bot itself is no expired session", async () => {
  answers(json({ error: "❌ Bu istek panelin kendi adresinden gelmedi!" }, 403));
  await expect(send("/x")).rejects.toBeInstanceOf(ApiError);
});

test("what is sent", async () => {
  const fetch = answers(json({ count: 1 }));
  expect(await send("/guilds/1/play", { text: "a" })).toEqual({ count: 1 });
  let [address, options] = fetch.mock.calls[0]!;
  expect(address).toBe("/api/guilds/1/play");
  expect(options).toMatchObject({ method: "POST", redirect: "manual", body: '{"text":"a"}' });
  expect(options.headers).toEqual({ "Content-Type": "application/json" });

  answers(json({}));
  await send("/x");
  const again = answers(json({}));
  await send("/x", { values: {} }, "PATCH");
  [address, options] = again.mock.calls[0]!;
  expect(options.method).toBe("PATCH");
});
