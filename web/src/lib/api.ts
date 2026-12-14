import "server-only";

import { apiUrl } from "./config";

const TIMEOUT_MS = 10_000;

/** The API answered with an error, or did not answer (status 0). */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    /** Stable, for programs. */
    readonly code: string,
    /** Written for people by the API. */
    readonly detail: string,
    /** Everything else in the problem details. */
    readonly extra: Readonly<Record<string, unknown>> = {},
    readonly retryAfterSeconds: number | null = null,
  ) {
    super(`API error ${status} ${code}`);
    this.name = "ApiError";
  }
}

export interface ApiRequest {
  method?: "GET" | "POST";
  token?: string;
  body?: unknown;
  headers?: Record<string, string>;
}

/**
 * Call the API from this server. The answer is trusted to have the shape in
 * api-schema.d.ts, which is generated from the API itself.
 */
export async function callApi<T>(path: string, request: ApiRequest = {}): Promise<T> {
  const headers = new Headers({ ...request.headers, Accept: "application/json" });
  if (request.token) headers.set("Authorization", `Bearer ${request.token}`);
  if (request.body !== undefined) headers.set("Content-Type", "application/json");

  let response: Response;
  let text: string;
  try {
    response = await fetch(apiUrl() + path, {
      method: request.method ?? "GET",
      headers,
      body: request.body === undefined ? undefined : JSON.stringify(request.body),
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    text = await response.text();
  } catch (error) {
    throw new ApiError(0, "unreachable", "The API did not answer.", {
      cause: error instanceof Error ? error.name : "unknown",
    });
  }
  if (!response.ok) throw toError(response, text);
  return (text ? JSON.parse(text) : undefined) as T;
}

function toError(response: Response, text: string): ApiError {
  const retryAfter = Number(response.headers.get("Retry-After"));
  const pause = Number.isFinite(retryAfter) && retryAfter > 0 ? Math.ceil(retryAfter) : null;
  let problem: Record<string, unknown> = {};
  try {
    const parsed: unknown = JSON.parse(text);
    if (typeof parsed === "object" && parsed !== null) problem = { ...parsed };
  } catch {
    // Not from our API, for example an error page of a proxy in between.
  }
  const { code, detail, ...extra } = problem;
  return new ApiError(
    response.status,
    typeof code === "string" ? code : "unexpected_answer",
    typeof detail === "string" ? detail : "The API answered with an error.",
    extra,
    pause,
  );
}
