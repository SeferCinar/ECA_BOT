// Sorting a list by hand, while others may change it too.

interface Entry {
  id: string;
}

/** Put the entry `id` in front of `before`, or at the end if that is null. */
export interface Move {
  id: string;
  before: string | null;
}

/** The place in a list of `count` rows of a row that is `top` pixels below the first one. */
export function targetOf(top: number, height: number, count: number): number {
  return Math.max(0, Math.min(count - 1, Math.round(top / height)));
}

/** How far the row at `index` moves to make room for the one that is dragged `from` `to`. */
export function shiftOf(index: number, from: number, to: number, height: number): number {
  if (from < index && index <= to) return -height;
  if (to <= index && index < from) return height;
  return 0;
}

export function movedTo<T>(list: T[], from: number, to: number): T[] {
  return list.toSpliced(from, 1).toSpliced(to, 0, ...list.slice(from, from + 1));
}

/** `list` after `move`, or as it is if that no longer fits to it. */
export function withMove<T extends Entry>(list: T[], { id, before }: Move): T[] {
  const entry = list.find((entry) => entry.id === id);
  if (!entry || before === id) return list;
  const others = list.filter((other) => other !== entry);
  const place = before === null ? others.length : others.findIndex((other) => other.id === before);
  return place < 0 ? list : others.toSpliced(place, 0, entry);
}

/** What a drop means for the list as it is `now`, when it was dragged in the older one, `seen`:
 * the entry goes between the neighbours that it got, as far as they are still there. */
export function placeOf(seen: Entry[], from: number, to: number, now: Entry[]): Move {
  const id = seen[from]!.id;
  const wanted = movedTo(seen, from, to);
  const others = now.filter((entry) => entry.id !== id);
  const placeNow = (entry: Entry) => others.findIndex((other) => other.id === entry.id);

  const after = wanted.slice(to + 1).find((entry) => placeNow(entry) >= 0);
  if (after) return { id, before: after.id };
  const behind = wanted.slice(0, to).findLast((entry) => placeNow(entry) >= 0);
  return { id, before: (behind && others[placeNow(behind) + 1]?.id) ?? null };
}

export type Step = "top" | "up" | "down";

/** Moves the entry `id` from where it is in `list`; null if it cannot go further. One that is gone
 * gets a move all the same: the server says why it is refused. */
export function stepOf(list: Entry[], id: string, step: Step): Move | null {
  const index = list.findIndex((entry) => entry.id === id);
  if (index < 0) return { id, before: null };
  if (index === (step === "down" ? list.length - 1 : 0)) return null;
  const place = { top: 0, up: index - 1, down: index + 2 }[step];
  return { id, before: list[place]?.id ?? null };
}

/** The entry after `id`, or else the one before it: where to go on when it is taken away. */
export function besides(list: Entry[], id: string): string | null {
  const index = list.findIndex((entry) => entry.id === id);
  if (index < 0) return null;
  return (list[index + 1] ?? list[index - 1])?.id ?? null;
}
