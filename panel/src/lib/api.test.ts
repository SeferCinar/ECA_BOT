import { afterEach, expect, test, vi } from "vitest";
import { ApiError, get, onExpired, send, SessionExpired, Unanswered, upload } from "./api";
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

test("only the bot itself answers", async () => {
  for (const response of [new TypeError("cut"), html(524), html(502)]) {
    answers(response);
    await expect(send("/x")).rejects.toBeInstanceOf(Unanswered);
  }
  for (const status of [400, 413, 500]) {
    answers(json({ error: "x" }, status));
    await expect(send("/x")).rejects.not.toBeInstanceOf(Unanswered);
  }
});

test("a file is sent as it is, nobody reads it", async () => {
  const fetch = answers(json({ text: "ok" }));
  const file = new File(["geheim"], "cookies.txt");
  const read = [vi.spyOn(file, "text"), vi.spyOn(file, "arrayBuffer"), vi.spyOn(file, "stream")];
  expect(await upload("/cookies", file, { "X-Upload-Id": "a1" })).toEqual({ text: "ok" });
  const [address, options] = fetch.mock.calls[0]!;
  expect(address).toBe("/api/cookies");
  expect(options).toMatchObject({ method: "POST", redirect: "manual" });
  expect(options.headers).toMatchObject({ "X-Upload-Id": "a1" });
  expect(options.body).toBe(file);
  for (const way of read) expect(way).not.toHaveBeenCalled();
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
