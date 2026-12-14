import type { Tone } from "@/components/badge";

import type { ApprovalStatus, CallStatus, RunStatus, TicketStatus } from "./types";

type Label = readonly [text: string, tone: Tone];

export const TICKET_STATUS: Record<TicketStatus, Label> = {
  open: ["Open", "info"],
  in_progress: ["In progress", "plain"],
  answered: ["Answered", "good"],
  needs_human: ["Needs a person", "warn"],
};

export const APPROVAL_STATUS: Record<ApprovalStatus, Label> = {
  pending: ["Waiting for a decision", "warn"],
  approved: ["Approved", "good"],
  rejected: ["Rejected", "bad"],
};

export const RUN_STATUS: Record<RunStatus, Label> = {
  queued: ["Queued", "plain"],
  running: ["Running", "info"],
  awaiting_approval: ["Waiting for approval", "warn"],
  completed: ["Completed", "good"],
  failed: ["Failed", "bad"],
};

export const CALL_STATUS: Record<CallStatus, Label> = {
  proposed: ["Proposed", "plain"],
  awaiting_approval: ["Waiting for approval", "warn"],
  approved: ["Approved, not carried out yet", "info"],
  executing: ["In progress, outcome not known yet", "info"],
  succeeded: ["Done", "good"],
  failed: ["Failed", "bad"],
  invalid: ["Not a valid call", "bad"],
  denied: ["Denied by policy", "bad"],
  rejected: ["Rejected by a person", "bad"],
  skipped: ["Skipped", "plain"],
  unresolved: ["Outcome unknown, needs checking", "bad"],
};

const POLICY_OUTCOME: Record<string, string> = {
  allow: "Allowed",
  needs_approval: "Needs approval",
  deny: "Denied",
};

export const policyOutcome = (outcome: string) => POLICY_OUTCOME[outcome] ?? words(outcome);

/** "model_output_truncated" as "model output truncated". */
export const words = (code: string) => code.replaceAll("_", " ");
