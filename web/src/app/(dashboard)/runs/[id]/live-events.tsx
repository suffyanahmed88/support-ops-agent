"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Time } from "@/components/time";
import { describeEvent } from "@/lib/describe-event";
import { followRun, type StreamState, type StreamToken } from "@/lib/run-stream";
import type { RunEvent } from "@/lib/types";

const STATE: Record<StreamState, string> = {
  connecting: "Connecting…",
  live: "Live. New events appear by themselves.",
  reconnecting: "Connection lost. Reconnecting…",
  finished: "The run has ended. This list is complete.",
  "signed-out": "Your session has ended. Sign in again to follow this run.",
  stopped: "Live updates are not available. Reload the page to see the latest state.",
};

/** Events that arrive together cause one refresh of the page around this list. */
const REFRESH_DELAY_MS = 150;

interface Props {
  runId: string;
  streamUrl: string;
  /** Events up to the moment the page was made. The stream continues after them. */
  initial: RunEvent[];
  active: boolean;
}

export function LiveEvents({ runId, streamUrl, initial, active }: Props) {
  const router = useRouter();
  const [events, setEvents] = useState(initial);
  const [state, setState] = useState<StreamState>(active ? "connecting" : "finished");
  // What the first render knew. Later renders bring nothing that the stream does not.
  const start = useRef({ after: initial.at(-1)?.seq ?? 0, active });

  useEffect(() => {
    const position = start.current;
    if (!position.active) return;
    let refresh: ReturnType<typeof setTimeout> | undefined;
    const stop = followRun({
      url: streamUrl,
      after: position.after,
      getToken: () => requestToken(runId),
      onState: setState,
      onEvent: (event) => {
        position.after = event.seq;
        setEvents((known) => [...known, event]);
        clearTimeout(refresh);
        refresh = setTimeout(() => router.refresh(), REFRESH_DELAY_MS);
      },
    });
    return () => {
      clearTimeout(refresh);
      stop();
    };
  }, [router, runId, streamUrl]);

  return (
    <>
      <p role="status" className={`hint stream stream-${state}`}>
        {STATE[state]}
      </p>
      <ol className="events">
        {events.map((event) => (
          <li key={event.seq}>
            <span className="hint">
              <Time value={event.created_at} />
            </span>
            <span className="untrusted">{describeEvent(event)}</span>
          </li>
        ))}
      </ol>
    </>
  );
}

async function requestToken(runId: string): Promise<StreamToken> {
  const path = `/api/runs/${encodeURIComponent(runId)}/stream-token`;
  const response = await fetch(path, { method: "POST" });
  if (response.status === 401) return "signed-out";
  if (response.status === 403 || response.status === 404) return "refused";
  if (!response.ok) throw new Error(`no stream token: ${response.status}`);
  return (await response.json()) as { token: string };
}
