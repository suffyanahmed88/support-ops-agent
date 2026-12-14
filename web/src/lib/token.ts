import "server-only";

import { ApiError, callApi } from "./api";
import type { Token } from "./types";

const production = process.env.NODE_ENV === "production";

/**
 * Holds the access token of the API. Scripts cannot read it and no other site can make the
 * browser send it with a form. The prefix makes browsers refuse a cookie that was set by
 * another subdomain or without HTTPS. Over plain HTTP it only works on this computer.
 */
export const SESSION_COOKIE = production ? "__Host-supportops_session" : "supportops_session";

const attributes = {
  name: SESSION_COOKIE,
  httpOnly: true,
  secure: production,
  // Not "strict", so that a link to an approval in a chat message opens signed in.
  sameSite: "lax",
  path: "/",
} as const;

export function sessionCookie(token: Token) {
  return { ...attributes, value: token.access_token, maxAge: token.expires_in };
}

/** Browsers ignore a removal that lacks the attributes which the prefix demands. */
export const removedSessionCookie = { ...attributes, value: "", maxAge: 0 } as const;

/**
 * Whether more than half of the token's life is over. This reads the token without checking
 * it, which is fine for choosing a moment to renew: the API checks it every time.
 */
export function isDueForRenewal(token: string, now = Date.now()): boolean {
  try {
    const claims: unknown = JSON.parse(
      Buffer.from(token.split(".")[1] ?? "", "base64url").toString(),
    );
    const { iat, exp } = claims as { iat: unknown; exp: unknown };
    if (typeof iat !== "number" || typeof exp !== "number") return true;
    return now / 1000 > (iat + exp) / 2;
  } catch {
    return true;
  }
}

export type Renewal = { token: Token } | "ended" | "unavailable";

export async function renew(token: string): Promise<Renewal> {
  try {
    return { token: await callApi<Token>("/v1/auth/renew", { method: "POST", token }) };
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return "ended";
    // The old token may still be good, so let the page try.
    return "unavailable";
  }
}
