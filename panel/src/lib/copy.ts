/** Put a text into the clipboard. Returns whether that worked. */
export async function copy(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return copyByHand(text); // over http, in a VPN for example, a page has no clipboard
  }
}

/** The old way: what is selected can always be copied. */
function copyByHand(text: string): boolean {
  const before = document.activeElement;
  const field = document.createElement("textarea");
  field.value = text;
  field.className = "unseen";
  // All that is not in the topmost dialog cannot be selected.
  const place = [...document.querySelectorAll("dialog:modal")].at(-1) ?? document.body;
  place.append(field);
  field.select();
  const isDone = document.execCommand("copy");
  field.remove();
  if (before instanceof HTMLElement) before.focus({ preventScroll: true });
  return isDone;
}
