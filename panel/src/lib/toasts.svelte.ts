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
