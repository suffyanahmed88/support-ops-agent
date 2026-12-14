import { expect, it } from "vitest";

import { fakeApi, unreachableApi } from "../../tests/fake-api";
import { ApiError, callApi } from "./api";

async function failure(path: string): Promise<ApiError> {
  const error = await callApi(path).catch((reason: unknown) => reason);
  expect(error).toBeInstanceOf(ApiError);
  return error as ApiError;
}

it("sends the token and a JSON body", async () => {
  await fakeApi(async (request, response) => {
    const chunks: Buffer[] = [];
    for await (const chunk of request) chunks.push(chunk as Buffer);
    response.end(
      JSON.stringify({
        method: request.method,
        url: request.url,
        authorization: request.headers.authorization,
        body: JSON.parse(Buffer.concat(chunks).toString()),
      }),
    );
  });
  expect(await callApi("/v1/x?y=1", { method: "POST", token: "t", body: { a: 1 } })).toEqual({
    method: "POST",
    url: "/v1/x?y=1",
    authorization: "Bearer t",
    body: { a: 1 },
  });
});

it("accepts an answer without a body", async () => {
  await fakeApi((_, response) => response.writeHead(204).end());
  expect(await callApi("/v1/auth/logout", { method: "POST" })).toBeUndefined();
});

it("keeps the code, the explanation and the extra facts of a problem", async () => {
  await fakeApi((_, response) =>
    response.writeHead(409, { "Content-Type": "application/problem+json" }).end(
      JSON.stringify({
        status: 409,
        code: "already_decided",
        detail: "Someone has already decided this.",
        decision: "approved",
      }),
    ),
  );
  expect(await failure("/")).toMatchObject({
    status: 409,
    code: "already_decided",
    detail: "Someone has already decided this.",
    extra: { decision: "approved" },
  });
});

it("reads how long to wait", async () => {
  await fakeApi((_, response) => response.writeHead(429, { "Retry-After": "7" }).end("{}"));
  expect(await failure("/")).toMatchObject({ status: 429, retryAfterSeconds: 7 });
});

it("survives an error page that is not from the API", async () => {
  await fakeApi((_, response) => response.writeHead(502).end("<h1>Bad gateway</h1>"));
  expect(await failure("/")).toMatchObject({ status: 502, code: "unexpected_answer" });
});

it("does not follow a redirect with the token", async () => {
  await fakeApi((_, response) => response.writeHead(302, { Location: "/elsewhere" }).end());
  expect(await failure("/")).toMatchObject({ status: 0, code: "unreachable" });
});

it("reports an API that is down", async () => {
  unreachableApi();
  expect(await failure("/")).toMatchObject({ status: 0, code: "unreachable" });
});
