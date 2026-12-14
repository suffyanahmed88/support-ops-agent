import { visibleText } from "@/lib/visible-text";

import { UntrustedText } from "./untrusted";

/**
 * Every field of a JSON object, exactly as it is stored. Nothing is left out or shortened,
 * because people decide on the basis of this.
 */
export function Values({ value, empty = "Empty" }: { value: unknown; empty?: string }) {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    return <UntrustedText>{asText(value)}</UntrustedText>;
  }
  const fields = Object.entries(value);
  if (fields.length === 0) return <p className="hint">{empty}</p>;
  return (
    <dl className="values">
      {fields.map(([name, field]) => (
        <div key={name}>
          <dt>{visibleText(name)}</dt>
          <dd>
            <UntrustedText>{asText(field)}</UntrustedText>
          </dd>
        </div>
      ))}
    </dl>
  );
}

function asText(value: unknown): string {
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}
