import { expect, it } from "vitest";

import { oneOf, withQuery } from "./query";

it("accepts only known values", () => {
  expect(oneOf("open", ["open", "answered"])).toBe("open");
  expect(oneOf("closed", ["open", "answered"])).toBeUndefined();
  expect(oneOf(["open", "open"], ["open"])).toBeUndefined();
});

it("escapes what it puts into an address", () => {
  expect(withQuery("/tickets", { status: undefined, before: "a&b=c" })).toBe(
    "/tickets?before=a%26b%3Dc",
  );
  expect(withQuery("/tickets", {})).toBe("/tickets");
});
