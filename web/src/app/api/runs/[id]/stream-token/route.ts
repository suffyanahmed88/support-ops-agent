import { cookies } from "next/headers";

import { ApiError, callApi } from "@/lib/api";
import { isSameOrigin } from "@/lib/same-origin";
import { SESSION_COOKIE } from "@/lib/token";

/**
 * The only token that reaches a script. It opens the event stream of this one run, for a
 * reader who may see it, and has to be used within seconds.
 */
export async function POST(
  request: Request,
  { params }: RouteContext<"/api/runs/[id]/stream-token">,
): Promise<Response> {
  if (!isSameOrigin(request.headers)) return answer(403, { code: "wrong_origin" });
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) return answer(401, { code: "not_signed_in" });
  const { id } = await params;
  try {
    const path = `/v1/runs/${encodeURIComponent(id)}/stream-token`;
    const issued = await callApi<{ token: string }>(path, { method: "POST", token });
    return answer(200, { token: issued.token });
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    return answer(error.status || 503, { code: error.code });
  }
}

function answer(status: number, body: Record<string, string>): Response {
  return Response.json(body, { status, headers: { "Cache-Control": "no-store" } });
}
