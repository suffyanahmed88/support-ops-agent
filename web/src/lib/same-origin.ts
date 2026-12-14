/**
 * Whether a request was made by one of our own pages. Browsers always send Origin with a
 * POST, and no page can forge it. Next.js does the same for actions, but not for route
 * handlers.
 */
export function isSameOrigin(headers: Headers): boolean {
  const host = headers.get("x-forwarded-host") ?? headers.get("host");
  try {
    return new URL(headers.get("origin") ?? "").host === host;
  } catch {
    return false;
  }
}
