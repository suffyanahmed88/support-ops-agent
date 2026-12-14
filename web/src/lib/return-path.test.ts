import { describe, expect, it } from "vitest";

import { HOME, safeReturnPath, signInPath } from "./return-path";

describe("safeReturnPath", () => {
  it("keeps a path of this application, with its query", () => {
    expect(safeReturnPath("/runs/1?after=2")).toBe("/runs/1?after=2");
  });

  it.each([
    undefined,
    "",
    "runs/1",
    "https://evil.example/",
    "//evil.example/",
    "/\\evil.example/",
    "/\t/evil.example/",
    "/.//evil.example/",
    "javascript:alert(1)",
    "/login?next=/login",
    ["/runs/1"],
  ])("refuses %j", (value) => {
    expect(safeReturnPath(value)).toBe(HOME);
  });
});

describe("signInPath", () => {
  it("remembers the page and why the operator is asked to sign in", () => {
    expect(signInPath("/approvals?status=all", true)).toBe(
      "/login?next=%2Fapprovals%3Fstatus%3Dall&expired=1",
    );
  });

  it("stays short when there is nothing to remember", () => {
    expect(signInPath("/", false)).toBe("/login");
  });
});
