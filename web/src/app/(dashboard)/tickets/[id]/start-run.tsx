"use client";

import { useActionState } from "react";

import { startRun } from "./actions";

export function StartRun({ ticketId }: { ticketId: string }) {
  const [state, action, pending] = useActionState(() => startRun(ticketId), null);
  return (
    <form action={action}>
      <div role="alert">{state && <p className="notice notice-bad">{state.error}</p>}</div>
      <button type="submit" className="button" disabled={pending}>
        {pending ? "Starting…" : "Start the agent"}
      </button>
    </form>
  );
}
