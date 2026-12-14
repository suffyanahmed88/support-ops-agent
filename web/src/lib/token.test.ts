import { expect, it } from "vitest";

import { isDueForRenewal, sessionCookie } from "./token";

function token(claims: object): string {
  return `header.${Buffer.from(JSON.stringify(claims)).toString("base64url")}.signature`;
}

it("renews in the second half of the token's life", () => {
  const issued = token({ iat: 1_000, exp: 1_900 });
  expect(isDueForRenewal(issued, 1_449_000)).toBe(false);
  expect(isDueForRenewal(issued, 1_451_000)).toBe(true);
});

it.each(["", "nonsense", "a.b.c", token({}), `x.${btoa("null")}.y`])(
  "asks the API about a token it cannot read: %s",
  (value) => {
    expect(isDueForRenewal(value)).toBe(true);
  },
);

it("keeps the token away from scripts and from other sites", () => {
  expect(sessionCookie({ access_token: "t", token_type: "bearer", expires_in: 900 })).toMatchObject(
    { value: "t", httpOnly: true, sameSite: "lax", path: "/", maxAge: 900 },
  );
});
