import { visibleText } from "@/lib/visible-text";

/**
 * Longer text from a customer, an article or the model. It is always plain text: nothing in
 * it becomes markup or a link, and invisible characters are spelled out.
 */
export function UntrustedText({ children }: { children: string }) {
  return <div className="untrusted">{visibleText(children)}</div>;
}
