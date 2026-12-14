import { beforeEach, expect, it, vi } from "vitest";

import { fakeApi, unreachableApi } from "../../../../../../tests/fake-api";
import { POST } from "./route";

const cookie = vi.hoisted(() => ({ value: undefined as string | undefined }));
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: () => cookie.value && { value: cookie.value } }),
}));

beforeEach(() => {
  cookie.value = "access";
});

function ask(headers: Record<string, string> = {}, id = "r1"): Promise<Response> {
  const request = new Request("http://internal:8101/x", {
    method: "POST",
    headers: { Host: "dashboard.example", Origin: "https://dashboard.example", ...headers },
  });
  return POST(request, { params: Promise.resolve({ id }) });
}

it("exchanges the access token, which itself is not given away", async () => {
  await fakeApi((request, response) => {
    expect(request.url).toBe("/v1/runs/..%2Fr1/stream-token");
    expect(request.headers.authorization).toBe("Bearer access");
    response.end(JSON.stringify({ token: "stream", other: "detail" }));
  });
  const response = await ask({}, "../r1");
  expect(await response.json()).toEqual({ token: "stream" });
  expect(response.headers.get("Cache-Control")).toBe("no-store");
});

it.each(["https://evil.example", "null", ""])("refuses the origin %j", async (origin) => {
  expect((await ask({ Origin: origin })).status).toBe(403);
});

it("asks a visitor to sign in", async () => {
  cookie.value = undefined;
  expect((await ask()).status).toBe(401);
});

it("passes on that the run does not exist", async () => {
  await fakeApi((_, response) => response.writeHead(404).end('{"code":"not_found"}'));
  expect((await ask()).status).toBe(404);
});

it("says so when the API is down", async () => {
  unreachableApi();
  expect((await ask()).status).toBe(503);
});
