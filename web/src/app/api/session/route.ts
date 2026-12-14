/** Does nothing itself: on the way here src/proxy.ts renews the token when that is due. */
export function POST(): Response {
  return new Response(null, { status: 204 });
}
