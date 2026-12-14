export const HOME = "/tickets";

/**
 * Where to go after signing in. The value comes from the address bar, so anything that
 * could lead to another site, or back to the sign-in page, becomes the home page.
 */
export function safeReturnPath(value: unknown): string {
  if (typeof value !== "string" || !value.startsWith("/")) return HOME;
  const base = "http://dashboard.invalid";
  let url: URL;
  try {
    // The same parser that browsers use, so tricks such as "/\\evil.example" are seen through.
    url = new URL(value, base);
  } catch {
    return HOME;
  }
  if (url.origin !== base || url.pathname.startsWith("//")) return HOME;
  if (url.pathname === "/" || url.pathname === "/login") return HOME;
  return url.pathname + url.search;
}

export function signInPath(returnTo: string | null, expired: boolean): string {
  const query = new URLSearchParams();
  const next = safeReturnPath(returnTo);
  if (next !== HOME) query.set("next", next);
  if (expired) query.set("expired", "1");
  return query.size ? `/login?${query}` : "/login";
}
