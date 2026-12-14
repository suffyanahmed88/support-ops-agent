"use server";

import { redirect } from "next/navigation";

import { ApiError } from "@/lib/api";
import { asOperator } from "@/lib/session";
import type { RunSummary } from "@/lib/types";

export async function startRun(ticketId: string): Promise<{ error: string }> {
  let runId: string;
  try {
    const path = `/v1/tickets/${encodeURIComponent(ticketId)}/runs`;
    runId = (await asOperator<RunSummary>(path, { method: "POST" })).id;
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    // Somebody else was faster. Their run is the one to look at.
    if (error.code === "run_already_active" && typeof error.extra.run_id === "string") {
      runId = error.extra.run_id;
    } else if (error.status === 403) {
      return { error: "Your role may not start the agent." };
    } else if (error.status === 429) {
      return { error: "Too many runs were started. Wait a minute and try again." };
    } else {
      return { error: "The agent could not be started. Try again in a moment." };
    }
  }
  redirect(`/runs/${encodeURIComponent(runId)}`);
}
