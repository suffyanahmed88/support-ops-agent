import { money } from "./money";
import type { Approval } from "./types";

/** What would be done, in words, from the arguments that would really be used. */
export function actionTitle(approval: Approval): string {
  switch (approval.tool_name) {
    case "issue_refund":
      return `Refund ${refundAmount(approval) ?? "of an unreadable amount"}`;
    case "send_reply":
      return "Send a reply to the customer";
    default:
      return `Use the tool ${approval.tool_name}`;
  }
}

export function refundAmount(approval: Approval): string | null {
  if (approval.tool_name !== "issue_refund") return null;
  const used: unknown = approval.final_arguments ?? approval.proposed_arguments;
  if (typeof used !== "object" || used === null || !("amount_cents" in used)) return null;
  return money(used.amount_cents, approval.currency);
}
