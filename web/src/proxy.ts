import { NextResponse, type NextRequest } from "next/server";

import { streamUrl } from "@/lib/config";
import { contentSecurityPolicy } from "@/lib/csp";
import { signInPath } from "@/lib/return-path";
import { PATH_HEADER } from "@/lib/session";
import {
  isDueForRenewal,
  removedSessionCookie,
  renew,
  SESSION_COOKIE,
  sessionCookie,
} from "@/lib/token";
import type { Token } from "@/lib/types";

/**
 * Runs before every page and action: sets the content security policy, renews the access
 * token of somebody who is working, and sends everybody else to the sign-in page. It is a
 * convenience and not a guard. Every read and every action is authorised by the API.
 */
export async function proxy(request: NextRequest): Promise<NextResponse> {
  const { pathname, search } = request.nextUrl;
  const signingIn = pathname === "/login";
  let token = request.cookies.get(SESSION_COOKIE)?.value;
  let renewed: Token | null = null;
  let expired = false;

  if (token && !signingIn && isDueForRenewal(token)) {
    const renewal = await renew(token);
    if (renewal === "ended") {
      token = undefined;
      expired = true;
      request.cookies.delete(SESSION_COOKIE);
    } else if (renewal !== "unavailable") {
      renewed = renewal.token;
      request.cookies.set(SESSION_COOKIE, renewed.access_token);
    }
  }

  // Actions and route handlers answer for themselves.
  const isPage = request.method === "GET" && !pathname.startsWith("/api/");
  if (!token && !signingIn && isPage) {
    const response = NextResponse.redirect(
      new URL(signInPath(pathname + search, expired), request.url),
    );
    if (expired) response.cookies.set(removedSessionCookie);
    return response;
  }

  const nonce = Buffer.from(crypto.getRandomValues(new Uint8Array(16))).toString("base64");
  const policy = contentSecurityPolicy(nonce, streamUrl(), process.env.NODE_ENV !== "production");
  const headers = new Headers(request.headers);
  headers.set(PATH_HEADER, pathname + search);
  headers.set("Content-Security-Policy", policy);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", policy);
  if (renewed) response.cookies.set(sessionCookie(renewed));
  return response;
}

export const config = { matcher: "/((?!_next/static|_next/image|icon.svg).*)" };
