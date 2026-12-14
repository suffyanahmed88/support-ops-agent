import { expect, it } from "vitest";

import { describeEvent } from "./describe-event";

const describe = (type: string, data: Record<string, unknown> = {}) =>
  describeEvent({ seq: 1, type, data, created_at: "2026-01-01T00:00:00Z" });

it("puts events into words", () => {
  expect(describe("model.responded", { step: 2, tools: ["issue_refund"] })).toBe(
    "Step 2 proposed issue_refund",
  );
  expect(
    describe("policy.decided", { tool: "issue_refund", outcome: "deny", rule: "refund.x" }),
  ).toBe("Policy for issue_refund: Denied (refund.x)");
  expect(describe("approval.decided", { decision: "approved", edited: true })).toBe(
    "A person approved the action after editing it",
  );
  expect(describe("tool.succeeded", { tool: "send_reply" })).toBe("send_reply: succeeded");
});

it("shows an event it does not know by its name", () => {
  expect(describe("run.paused")).toBe("run.paused");
});

it("spells out invisible characters in a tool name made up by the model", () => {
  expect(describe("tool.invalid", { tool: `send${String.fromCodePoint(0x200b)}_reply` })).toBe(
    "send[U+200B]_reply: invalid",
  );
});
