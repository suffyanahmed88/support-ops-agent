"use client";

import { useActionState, useEffect, useRef } from "react";

import { decide } from "./actions";

/**
 * Stays on the page after the decision, because its message has to outlive the form: the
 * answer to "approve" can be that somebody else was faster.
 */
export function Decision({ approvalId, pending }: { approvalId: string; pending: boolean }) {
  const [result, action, busy] = useActionState(decide.bind(null, approvalId), null);
  const message = useRef<HTMLParagraphElement>(null);

  // The button that had the focus may be gone.
  useEffect(() => {
    if (result) message.current?.focus();
  }, [result]);

  return (
    <>
      <div role="alert">
        {result && (
          <p ref={message} tabIndex={-1} className={`notice notice-${result.tone}`}>
            {result.message}
          </p>
        )}
      </div>
      {pending && (
        <form action={action} className="stack">
          <div className="field">
            <label htmlFor="note">Reason or note (optional)</label>
            <textarea
              id="note"
              name="note"
              rows={3}
              maxLength={1000}
              aria-describedby="note-hint"
            />
            <p id="note-hint" className="hint">
              Kept with the decision. If you reject, the agent reads it too.
            </p>
          </div>
          <div className="buttons">
            <button name="decision" value="approve" className="button" disabled={busy}>
              Approve
            </button>
            <button name="decision" value="reject" className="button button-bad" disabled={busy}>
              Reject
            </button>
          </div>
        </form>
      )}
    </>
  );
}
