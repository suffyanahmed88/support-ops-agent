import { expect, it } from "vitest";

import { visibleText } from "./visible-text";

it.each([
  ["plain text, with\n\ttabs and lines", "plain text, with\n\ttabs and lines"],
  ["Windows\r\nlines", "Windows\nlines"],
  [
    "Café 日本語 شكرا 👩\u200d💻 👩🏽\u200d🚀 ❤\ufe0f\u200d🔥",
    "Café 日本語 شكرا 👩\u200d💻 👩🏽\u200d🚀 ❤\ufe0f\u200d🔥",
  ],
  ["amount \u202e00.21\u202c", "amount [U+202E]00.21[U+202C]"],
  ["help.org\u200d-a.example", "help.org[U+200D]-a.example"],
  ["zero\u200bwidth\ufeff", "zero[U+200B]width[U+FEFF]"],
  ["\u{e0041}hidden", "[U+E0041]hidden"],
  ["escape \u001b[31m", "escape [U+001B][31m"],
  ["<b>not markup</b>", "<b>not markup</b>"],
])("shows %j as %j", (text, shown) => {
  expect(visibleText(text)).toBe(shown);
});
