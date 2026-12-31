// Requests to the bot. All addresses are under /api.

/** The message says in Turkish what went wrong, in the words of the bot if it answered. */
export class ApiError extends Error {
  constructor(
    message: string,
    /** The bot itself said no, so asking the same again leads to the same. */
    readonly isRefusal = false,
  ) {
    super(message);
  }
}

/** Nobody knows what became of the request: the connection was cut, or a proxy answered in place
 * of the bot. It may do it all the same. */
export class Unanswered extends ApiError {}

/** Cloudflare wants a new login. Only loading the page again leads there. */
export class SessionExpired extends Error {}

const UNREACHABLE = "Bota ulaşılamıyor. Birazdan tekrar dene.";

let tellExpired = () => {};

/** `callback` hears of every request that found the session expired. There is one: Live. */
export function onExpired(callback: () => void): void {
  tellExpired = callback;
}

/** Gives up after `seconds`: YouTube Music can take most of a minute. */
export function get<T>(path: string, seconds = 60): Promise<T> {
  return ask<T>(path, { signal: AbortSignal.timeout(seconds * 1000) });
}

/** `body` goes as JSON. No time limit, as the bot does it also if nobody waits any more. */
export function send<T>(path: string, body?: object, method = "POST"): Promise<T> {
  if (body === undefined) return ask<T>(path, { method });
  const headers = { "Content-Type": "application/json" };
  return ask<T>(path, { method, headers, body: JSON.stringify(body) });
}

/** The file goes from the disk into the request, nothing here reads it. */
export function upload<T>(path: string, file: File, more: Record<string, string>): Promise<T> {
  const headers = { "Content-Type": "text/plain", ...more };
  return ask<T>(path, { method: "POST", headers, body: file });
}

async function ask<T>(path: string, options: RequestInit): Promise<T> {
  let response: Response;
  let answer: unknown;
  try {
    // Followed, the way to the login would look like a network error: it is another site.
    response = await fetch(`/api${path}`, { ...options, redirect: "manual" });
    answer = isJson(response) ? await response.json() : undefined;
  } catch {
    throw new Unanswered(UNREACHABLE);
  }
  if (isLogin(response)) {
    tellExpired();
    throw new SessionExpired("Oturumun süresi doldu.");
  }
  // Without JSON it was not the bot that answered, but the proxy in front of it.
  if (answer === undefined) throw new Unanswered(UNREACHABLE);
  if (!response.ok) throw new ApiError(errorIn(answer) ?? UNREACHABLE, response.status < 500);
  return answer as T;
}

function isLogin(response: Response): boolean {
  const refused = response.status === 401 || response.status === 403;
  return response.type === "opaqueredirect" || (refused && !isJson(response));
}

function isJson(response: Response): boolean {
  return response.headers.get("Content-Type")?.startsWith("application/json") ?? false;
}

function errorIn(answer: unknown): string | null {
  const found = typeof answer === "object" && answer !== null && "error" in answer;
  return found && typeof answer.error === "string" ? answer.error : null;
}
