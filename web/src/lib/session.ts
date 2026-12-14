import "server-only";

import { cookies, headers } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { cache } from "react";

import { ApiError, callApi, type ApiRequest } from "./api";
import { signInPath } from "./return-path";
import { SESSION_COOKIE } from "./token";
import type { Environment, Operator, Role } from "./types";

/** Set by the proxy on every request, also when a client sends its own. */
export const PATH_HEADER = "x-dashboard-path";

/**
 * Call the API as the signed-in operator. The API decides what this operator may see and do.
 * An operator whose session has ended is sent to the sign-in page.
 */
export async function asOperator<T>(
  path: string,
  request: Omit<ApiRequest, "token"> = {},
): Promise<T> {
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  try {
    if (!token) throw new ApiError(401, "not_signed_in", "Sign in first.");
    return await callApi<T>(path, { ...request, token });
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      redirect(signInPath((await headers()).get(PATH_HEADER), true));
    }
    throw error;
  }
}

/** Read something for a page, which shows "not found" when the API says so. */
export async function read<T>(path: string): Promise<T> {
  try {
    return await asOperator<T>(path);
  } catch (error) {
    // An identifier in the address that is not a valid one answers 422.
    if (error instanceof ApiError && (error.status === 404 || error.status === 422)) notFound();
    throw error;
  }
}

/** The operator of this request. Asked once, however many components need it. */
export const currentOperator = cache(() => asOperator<Operator>("/v1/auth/me"));
export const currentEnvironment = cache(() => asOperator<Environment>("/v1/environment"));

const RANK: Record<Role, number> = { viewer: 0, agent: 1, approver: 2, admin: 3 };

/** For hiding what would be refused anyway. The check that counts is the one in the API. */
export function hasRole(operator: Operator, atLeast: Role): boolean {
  return RANK[operator.role] >= RANK[atLeast];
}
