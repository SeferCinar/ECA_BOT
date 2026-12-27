import { expect, test } from "vitest";
import { addedText, importedText, type Added } from "./added";
import { pieces } from "./markup";

const added = (changes: Partial<Added> = {}): Added => ({
  count: 1,
  title: "Yol",
  position: 3,
  connected: true,
  paused: false,
  ...changes,
});
/** As it is shown, without the invisible signs around names. */
const shown = (text: string) =>
  pieces(text)
    .map((piece) => piece.text)
    .join("")
    .replace(/[\u2068\u2069]/g, "");

test("a song that was added", () => {
  expect(shown(addedText(added()))).toBe("Yol kuyruğa eklendi, 3. sırada.");
  expect(shown(addedText(added({ position: 0 })))).toBe("Yol birazdan çalıyor.");
  expect(shown(addedText(added({ paused: true })))).toBe(
    "Yol kuyruğa eklendi, 3. sırada. Müzik duraklatılmış.",
  );
});

test("nothing is said to play without a voice channel", () => {
  expect(shown(addedText(added({ position: 0, connected: false })))).toBe("Yol kuyruğa eklendi.");
});

test("a link that was not looked up yet has no title", () => {
  const title = "https://www.youtube.com/watch?v=dQw4w9WgXcQ";
  expect(shown(addedText(added({ title })))).toBe("Şarkı kuyruğa eklendi, 3. sırada.");
});

test("a list that was added", () => {
  const list = added({ count: 25, title: "Yağmurlu Günler" });
  expect(shown(addedText(list, true))).toBe("Yağmurlu Günler listesinden 25 şarkı kuyruğa eklendi.");
  expect(shown(addedText({ ...list, title: "" }, true))).toBe("Listeden 25 şarkı kuyruğa eklendi.");
});

test("titles stay as they are, only long ones are cut", () => {
  for (const title of ["**x** `y` \\", "*", "a**b", "<b>HTML</b>", "\\*"]) {
    expect(shown(addedText(added({ title })))).toBe(`${title} kuyruğa eklendi, 3. sırada.`);
  }
  expect(shown(addedText(added({ title: "ü".repeat(300) }))).length).toBeLessThan(150);
});

test("songs that were copied into a list", () => {
  const done = { name: "Yol", count: 40, repeated: 0, cut: false };
  expect(shown(importedText(done))).toBe("Yol listesine 40 şarkı aktarıldı.");
  expect(shown(importedText({ ...done, count: 38, repeated: 2 }))).toBe(
    "Yol listesine 38 şarkı aktarıldı, 2 şarkı zaten listedeydi.",
  );
  expect(shown(importedText({ ...done, cut: true }))).toBe(
    "Yol listesine 40 şarkı aktarıldı. Kaynak daha uzun, hepsi sığmadı.",
  );
});

test("songs of a list that did not come along", () => {
  const list = added({ count: 25, title: "Yol" });
  const start = "Yol listesinden 25 şarkı kuyruğa eklendi.";
  expect(shown(addedText({ ...list, missing: 0, cut: false }, true))).toBe(start);
  expect(shown(addedText({ ...list, missing: 2 }, true))).toBe(
    `${start} 2 şarkının dosyası artık yok, atlandı.`,
  );
  expect(shown(addedText({ ...list, cut: true }, true))).toBe(
    `${start} Liste daha uzun, gerisi alınmadı.`,
  );
});
