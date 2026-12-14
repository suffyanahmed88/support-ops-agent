/**
 * An amount in minor units as text with the currency code, such as "USD 89.00". Null when
 * it is not a whole number, so that a malformed amount is never shown as a plausible one.
 */
export function money(minorUnits: unknown, currency: string): string | null {
  if (typeof minorUnits !== "number" || !Number.isSafeInteger(minorUnits)) return null;
  const format = new Intl.NumberFormat("en", {
    style: "currency",
    currency,
    currencyDisplay: "code",
  });
  const digits = format.resolvedOptions().maximumFractionDigits ?? 2;
  return format.format(minorUnits / 10 ** digits).replace(/\s/g, " ");
}
