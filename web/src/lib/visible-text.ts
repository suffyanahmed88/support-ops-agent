/**
 * Characters that change what a reader sees without being visible themselves: controls,
 * text direction overrides, zero-width characters and the invisible "tag" letters that can
 * carry instructions to a model. The joiner inside emoji sequences is left alone.
 */
const INVISIBLE =
  /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u00ad\u061c\u180e\u200b\u200c\u200e\u200f\u2028-\u202e\u2060-\u206f\ufeff\ufff9-\ufffb\u{e0000}-\u{e007f}]|(?<!\p{Extended_Pictographic}[\ufe0f\u{1f3fb}-\u{1f3ff}]*)\u200d/gu;

/**
 * Text from customers, articles and the model, in a form that hides nothing: an invisible
 * character appears as its code. Lines and tabs are kept, with any kind of line ending.
 */
export function visibleText(text: string): string {
  return text.replace(/\r\n?/g, "\n").replace(INVISIBLE, (character) => {
    const code = character.codePointAt(0) ?? 0;
    return `[U+${code.toString(16).toUpperCase().padStart(4, "0")}]`;
  });
}
