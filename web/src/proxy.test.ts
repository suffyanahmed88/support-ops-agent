import { NextRequest } from "next/server";
import { beforeEach, expect, it, vi } from "vitest";

import { fakeApi, unreachableApi } from "../tests/fake-api";
import { PATH_HEADER } from "./lib/session";
import { SESSION_COOKIE } from "./lib/token";
import { proxy } from "./proxy";

const now = Math.floor(Date.now() / 1000);
const token = (age: number) =>
  `h.${Buffer.from(JSON.stringify({ iat: now - age, exp: now - age + 900 })).toString("base64url")}.s`;
const FRESH = token(60);
const OLD = token(600);

function visit(path: string, cookie?: string, init: { method?: string; headers?: object } = {}) {
  const headers = new Headers({ ...init.headers });
  if (cookie) headers.set("Cookie", `${SESSION_COOKIE}=${cookie}`);
  return proxy(
    new NextRequest(`http://dashboard.example${path}`, { method: init.method, headers }),
  );
}

/** What the page behind the proxy sees. Next.js passes changed request headers this way. */
const seenByPage = (response: Response, header: string) =>
  response.headers.get(`x-middleware-request-${header}`);

beforeEach(() => vi.stubEnv("SUPPORTOPS_STREAM_URL", "wss://stream.example/base"));

it("sends a visitor to the sign-in page and remembers where they were going", async () => {
  const response = await visit("/runs/7?x=1");
  expect(response.headers.get("Location")).toBe(
    "http://dashboard.example/login?next=%2Fruns%2F7%3Fx%3D1",
  );
});

it("leaves a fresh token alone", async () => {
  unreachableApi();
  const response = await visit("/tickets", FRESH);
  expect(response.headers.get("Set-Cookie")).toBeNull();
  expect(seenByPage(response, "cookie")).toBe(`${SESSION_COOKIE}=${FRESH}`);
});

it("renews an older token for the browser and for the page being made", async () => {
  await fakeApi((request, response) => {
    expect(request.url).toBe("/v1/auth/renew");
    expect(request.headers.authorization).toBe(`Bearer ${OLD}`);
    response.end(JSON.stringify({ access_token: FRESH, token_type: "bearer", expires_in: 900 }));
  });
  const response = await visit("/tickets", OLD);
  expect(response.headers.get("Set-Cookie")).toMatch(
    new RegExp(`^${SESSION_COOKIE}=${FRESH};.*Max-Age=900.*HttpOnly`),
  );
  expect(seenByPage(response, "cookie")).toBe(`${SESSION_COOKIE}=${FRESH}`);
});

it("forgets a session that has ended", async () => {
  await fakeApi((_, response) => response.writeHead(401).end("{}"));
  const response = await visit("/tickets", OLD);
  expect(response.headers.get("Location")).toBe("http://dashboard.example/login?expired=1");
  expect(response.headers.get("Set-Cookie")).toMatch(/Max-Age=0/);
});

it("keeps the old token when the API cannot renew it right now", async () => {
  unreachableApi();
  const response = await visit("/tickets", OLD);
  expect(response.headers.get("Location")).toBeNull();
  expect(seenByPage(response, "cookie")).toBe(`${SESSION_COOKIE}=${OLD}`);
});

it("does not redirect an action, which answers for itself", async () => {
  const response = await visit("/tickets", undefined, { method: "POST" });
  expect(response.headers.get("Location")).toBeNull();
});

it("overwrites a path header sent by the client", async () => {
  const response = await visit("/tickets", FRESH, { headers: { [PATH_HEADER]: "/elsewhere" } });
  expect(seenByPage(response, PATH_HEADER)).toBe("/tickets");
});

it("allows connections to this server and the event stream only, with a new nonce each time", async () => {
  const policies = await Promise.all(
    [1, 2].map(async () => {
      const response = await visit("/login");
      return response.headers.get("Content-Security-Policy") ?? "";
    }),
  );
  expect(policies[0]).toContain("connect-src 'self' wss://stream.example;");
  expect(policies[0]).not.toBe(policies[1]);
});
