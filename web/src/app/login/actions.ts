"use server";

import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";

import { ApiError, callApi } from "@/lib/api";
import { trustsForwardedFor } from "@/lib/config";
import { safeReturnPath } from "@/lib/return-path";
import { SESSION_COOKIE, removedSessionCookie, sessionCookie } from "@/lib/token";
import type { Token } from "@/lib/types";

export interface SignInState {
  email: string;
  error: string | null;
}

// Next.js refuses an action whose Origin is not this host, and the session cookie is not
// sent along with a request that another site makes.

export async function signIn(_: SignInState, form: FormData): Promise<SignInState> {
  const email = String(form.get("email") ?? "");
  const password = String(form.get("password") ?? "");
  let token: Token;
  try {
    token = await callApi<Token>("/v1/auth/login", {
      method: "POST",
      body: { email, password },
      headers: await clientAddress(),
    });
  } catch (error) {
    return { email, error: explain(error) };
  }
  (await cookies()).set(sessionCookie(token));
  redirect(safeReturnPath(form.get("next")));
}

export async function signOut(): Promise<void> {
  const jar = await cookies();
  const token = jar.get(SESSION_COOKIE)?.value;
  if (token) {
    // If the API cannot be reached, the browser still forgets the token, which then
    // expires within minutes.
    await callApi("/v1/auth/logout", { method: "POST", token }).catch((error: unknown) => {
      if (!(error instanceof ApiError)) throw error;
      if (error.status !== 401) console.error("sign-out did not reach the API", error.code);
    });
  }
  jar.set(removedSessionCookie);
  redirect("/login");
}

/** The entry that our own reverse proxy appended. Earlier ones are the client's own claims. */
async function clientAddress(): Promise<Record<string, string>> {
  if (!trustsForwardedFor()) return {};
  const address = (await headers()).get("x-forwarded-for")?.split(",").at(-1)?.trim();
  return address ? { "X-Forwarded-For": address } : {};
}

function explain(error: unknown): string {
  if (!(error instanceof ApiError)) throw error;
  switch (error.status) {
    case 401:
    case 422:
      return "The email or password is incorrect.";
    case 429:
      return `Too many attempts. Try again in ${error.retryAfterSeconds ?? 60} seconds.`;
    default:
      return "Signing in is not possible right now. Try again in a moment.";
  }
}
