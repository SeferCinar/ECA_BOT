// The little markdown in texts of the bot, which are written for Discord too.

export interface Piece {
  text: string;
  bold: boolean;
  code: boolean;
}

// In this order: a sign that was escaped, code, the sign for bold.
const SIGNS = /\\([!-/:-@[-`{-~])|`([^`]+)`|\*\*/g;

/** `text` in parts that look different. Whatever is in it stays text. */
export function pieces(text: string): Piece[] {
  const found: Piece[] = [];
  let bold = false;
  let end = 0;

  const add = (text: string, code = false) => {
    const last = found.at(-1);
    if (last && last.bold === bold && !last.code && !code) last.text += text;
    else if (text) found.push({ text, bold, code });
  };

  for (const match of text.matchAll(SIGNS)) {
    const [whole, escaped, code] = match;
    add(text.slice(end, match.index));
    end = match.index + whole.length;
    if (escaped !== undefined) add(escaped);
    else if (code !== undefined) add(code, true);
    else if (bold ? found.at(-1)?.bold : closes(text, end)) bold = !bold;
    else add(whole);
  }
  add(text.slice(end));
  return found;
}

/** A title or a name for the middle of such a text: its own signs stay signs. */
export function escaped(name: string): string {
  return name.replace(/[\\`*]/g, "\\$&");
}

/** Whether the bold text that would begin at `start` also ends, and is not empty. */
function closes(text: string, start: number): boolean {
  for (const match of text.slice(start).matchAll(SIGNS)) {
    if (match[0] === "**") return match.index > 0;
  }
  return false;
}
