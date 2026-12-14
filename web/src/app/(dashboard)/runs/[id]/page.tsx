import type { Metadata } from "next";
import Link from "next/link";

import { Badge } from "@/components/badge";
import { Time } from "@/components/time";
import { UntrustedText } from "@/components/untrusted";
import { streamUrl } from "@/lib/config";
import { RUN_STATUS, words } from "@/lib/labels";
import { cost, count, provenance } from "@/lib/provenance";
import { read } from "@/lib/session";
import type { ApprovalPage, RunDetail, RunEvent } from "@/lib/types";
import { visibleText } from "@/lib/visible-text";

import { LiveEvents } from "./live-events";
import { Steps } from "./steps";

export const metadata: Metadata = { title: "Agent run" };

const EVENTS_PER_READ = 100;

export default async function RunPage({ params }: PageProps<"/runs/[id]">) {
  const id = encodeURIComponent((await params).id);
  // Events first: whatever happens after this read arrives through the stream.
  const events = await readEvents(id);
  const run = await read<RunDetail>(`/v1/runs/${id}`);
  const held =
    run.status === "awaiting_approval"
      ? await read<ApprovalPage>(`/v1/approvals?status=pending&run_id=${id}`)
      : null;
  const [label, tone] = RUN_STATUS[run.status];
  return (
    <>
      <p>
        <Link href={`/tickets/${run.ticket_id}`}>Back to the ticket</Link>
      </p>
      <h1>Agent run</h1>
      <p className="meta">
        <Badge tone={tone}>{label}</Badge>
        <span>
          Started <Time value={run.created_at} />
        </span>
        {run.finished_at && (
          <span>
            Ended <Time value={run.finished_at} />
          </span>
        )}
      </p>
      {held?.items.map((approval) => (
        <p key={approval.id} className="notice notice-warn">
          The agent is waiting for a person.{" "}
          <Link href={`/approvals/${approval.id}`}>Review the held action</Link>
        </p>
      ))}
      {run.stop_reason && (
        <p className="notice notice-bad">
          The run stopped early: {visibleText(words(run.stop_reason))}.
        </p>
      )}
      <p className="hint facts">
        <span>{provenance(visibleText(run.provider))}</span>
        <span>
          {run.steps_used} of {run.max_steps} steps
        </span>
        <span>
          {count(run.input_tokens + run.output_tokens)} of {count(run.max_tokens)} tokens
        </span>
        <span>{cost(run.cost_usd)}</span>
      </p>
      {run.summary && (
        <section className="card" aria-labelledby="summary">
          <h2 id="summary">Summary by the agent</h2>
          <UntrustedText>{run.summary}</UntrustedText>
        </section>
      )}
      <div className="columns">
        <section aria-labelledby="steps">
          <h2 id="steps">Steps</h2>
          <Steps steps={run.steps} />
        </section>
        <section aria-labelledby="events">
          <h2 id="events">Events</h2>
          <LiveEvents
            key={run.id}
            runId={run.id}
            streamUrl={`${streamUrl()}/v1/runs/${run.id}/events/stream`}
            initial={events}
            active={run.finished_at === null}
          />
        </section>
      </div>
    </>
  );
}

async function readEvents(id: string): Promise<RunEvent[]> {
  const events: RunEvent[] = [];
  for (;;) {
    const after = events.at(-1)?.seq ?? 0;
    const page = await read<RunEvent[]>(
      `/v1/runs/${id}/events?after=${after}&limit=${EVENTS_PER_READ}`,
    );
    events.push(...page);
    if (page.length < EVENTS_PER_READ) return events;
  }
}
