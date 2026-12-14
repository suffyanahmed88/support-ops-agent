"use server";

import { refresh } from "next/cache";

import { ApiError } from "@/lib/api";
import { APPROVAL_STATUS } from "@/lib/labels";
import { asOperator, currentOperator } from "@/lib/session";
import type { Approval } from "@/lib/types";
import { visibleText } from "@/lib/visible-text";

export interface DecisionResult {
  tone: "good" | "warn" | "bad";
  message: string;
}

const PAST = { approve: "approved", reject: "rejected" } as const;

export async function decide(
  approvalId: string,
  _: DecisionResult | null,
  form: FormData,
): Promise<DecisionResult> {
  const decision = form.get("decision");
  if (decision !== "approve" && decision !== "reject") {
    return { tone: "bad", message: "Choose to approve or to reject." };
  }
  const note = String(form.get("note") ?? "").trim() || null;
  const path = `/v1/approvals/${encodeURIComponent(approvalId)}`;
  try {
    await asOperator(`${path}/decision`, { method: "POST", body: { decision, note } });
    return { tone: "good", message: `You ${PAST[decision]} this action. The run continues.` };
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    return error.code === "already_decided" ? await describeFirstDecision(path) : explain(error);
  } finally {
    refresh();
  }
}

/** Only the first decision counts. Say whose it was. */
async function describeFirstDecision(path: string): Promise<DecisionResult> {
  const [approval, operator] = await Promise.all([asOperator<Approval>(path), currentOperator()]);
  const decision = APPROVAL_STATUS[approval.status][0].toLowerCase();
  if (approval.decided_by === operator.id) {
    return { tone: "warn", message: `You had already ${decision} this action.` };
  }
  const name = visibleText(approval.decided_by_name ?? "Somebody else");
  return {
    tone: "warn",
    message: `${name} was faster and ${decision} this action. Your decision was not recorded.`,
  };
}

function explain(error: ApiError): DecisionResult {
  switch (error.status) {
    case 403:
      return { tone: "bad", message: "Your role may not decide. Nothing was recorded." };
    case 422:
      return {
        tone: "bad",
        message: `This cannot be approved as it is: ${visibleText(error.detail)} Nothing was recorded.`,
      };
    default:
      return {
        tone: "bad",
        message:
          "The API did not confirm the decision. This page shows whether it was recorded. " +
          "If it was not, try again: a decision only ever counts once.",
      };
  }
}
