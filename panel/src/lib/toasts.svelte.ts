// Short messages at the edge of the page.

import { ApiError, SessionExpired } from "./api";

export interface Toast {
  id: number;
  text: string;
  isError: boolean;
}

const SECONDS = { info: 4, error: 8 };
const MOST = 3; // at a time

let shown = $state.raw<Toast[]>([]);
let last = 0;
let told = 0; // the last one that was shown

export const toasts = {
  get shown() {
    return shown;
  },
};

/** Tell something. Bold and code in the texts of the bot are understood. */
export function say(text: string): void {
  add(text, false);
}

/** Tell what went wrong with a request. */
export function fail(error: unknown): void {
  if (error instanceof SessionExpired) return; // the strip at the top tells it, and stays
  add(textOf(error), true);
}

/** Those for a place on the page. A dialog that opens or closes has a new one, and screen readers
 * have to know it before something is added: until then it only has what was told already. */
export function toastsFor(isKnown: boolean): Toast[] {
  return shown.filter(({ id }) => isKnown || id <= told);
}

/** They have been shown. */
export function markTold(toasts: Toast[]): void {
  told = Math.max(told, toasts.at(-1)?.id ?? 0);
}

/** What went wrong with a request, in words for the page. */
export function textOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof SessionExpired) return error.message;
  console.error(error);
  return "Beklenmeyen bir hata oluştu, tekrar dene.";
}

export function dismiss(id: number): void {
  shown = shown.filter((toast) => toast.id !== id);
}

function add(text: string, isError: boolean): void {
  const id = ++last;
  const others = shown.filter((toast) => toast.text !== text);
  shown = [...others.slice(1 - MOST), { id, text, isError }];
  setTimeout(() => dismiss(id), (isError ? SECONDS.error : SECONDS.info) * 1000);
}
