export type SearchParams = Record<string, string | string[] | undefined>;

/** One value of a fixed set, or undefined. Anything else in the address is ignored. */
export function oneOf<T extends string>(
  value: SearchParams[string],
  allowed: readonly T[],
): T | undefined {
  return allowed.find((item) => item === value);
}

export function single(value: SearchParams[string]): string | undefined {
  return typeof value === "string" ? value : undefined;
}

/** A path with the given parameters, leaving out the undefined ones. */
export function withQuery(path: string, parameters: Record<string, string | undefined>): string {
  const query = new URLSearchParams();
  for (const [name, value] of Object.entries(parameters)) {
    if (value !== undefined) query.set(name, value);
  }
  return query.size ? `${path}?${query}` : path;
}
