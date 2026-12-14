/** Who made a step: "scripted", or the provider and its model as "anthropic/claude-…". */
export function provenance(provider: string): string {
  if (provider === "scripted") return "Scripted provider, no model";
  const slash = provider.indexOf("/");
  if (slash < 0) return `Provider ${provider}`;
  return `Provider ${provider.slice(0, slash)}, model ${provider.slice(slash + 1)}`;
}

/**
 * An estimated cost in US dollars. Null means that the price of the model is not known, which
 * is not the same as free. The API sends decimal text, for small amounts also as "1.2E-7",
 * and stores ten decimals.
 */
export function cost(amount: string | null): string {
  const value = amount === null ? Number.NaN : Number(amount);
  if (!Number.isFinite(value)) return "Cost unknown";
  const [whole = "0", fraction = ""] = value.toFixed(10).split(".");
  return `Estimated cost US$${whole}.${fraction.replace(/0+$/, "").padEnd(2, "0")}`;
}

export const count = (value: number) => value.toLocaleString("en");
