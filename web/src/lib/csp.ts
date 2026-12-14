/** Only our own scripts and styles run, and the browser talks only to us and to the stream. */
export function contentSecurityPolicy(
  nonce: string,
  streamUrl: string,
  development: boolean,
): string {
  return [
    "default-src 'none'",
    // React uses eval for error messages in development only.
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${development ? " 'unsafe-eval'" : ""}`,
    `style-src 'self' ${development ? "'unsafe-inline'" : `'nonce-${nonce}'`}`,
    "img-src 'self' data:",
    "font-src 'self'",
    `connect-src 'self' ${new URL(streamUrl).origin}`,
    "manifest-src 'self'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}
