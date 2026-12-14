import type { Metadata } from "next";
import Link from "next/link";

import { Badge } from "@/components/badge";
import { Time } from "@/components/time";
import { UntrustedText } from "@/components/untrusted";
import { TICKET_STATUS } from "@/lib/labels";
import { read } from "@/lib/session";
import type { TicketDetail } from "@/lib/types";
import { visibleText } from "@/lib/visible-text";

export const metadata: Metadata = { title: "Ticket" };

export default async function TicketPage({ params }: PageProps<"/tickets/[id]">) {
  const { id } = await params;
  const ticket = await read<TicketDetail>(`/v1/tickets/${encodeURIComponent(id)}`);
  const [label, tone] = TICKET_STATUS[ticket.status];
  return (
    <>
      <p>
        <Link href="/tickets">All tickets</Link>
      </p>
      <h1>{visibleText(ticket.subject)}</h1>
      <p className="meta">
        <Badge tone={tone}>{label}</Badge>
        <span>
          {visibleText(ticket.customer_name)} ({visibleText(ticket.customer_email)})
        </span>
        <Time value={ticket.created_at} />
      </p>

      {ticket.status === "needs_human" && (
        <section className="notice notice-warn" aria-labelledby="handed-over">
          <h2 id="handed-over">
            Handed to a person
            {ticket.assigned_team && `: ${visibleText(ticket.assigned_team)} team`}
          </h2>
          {ticket.escalation_summary && <UntrustedText>{ticket.escalation_summary}</UntrustedText>}
        </section>
      )}

      <section className="card" aria-labelledby="message">
        <h2 id="message">Message from the customer</h2>
        <UntrustedText>{ticket.body}</UntrustedText>
      </section>

      <section className="card" aria-labelledby="replies">
        <h2 id="replies">Replies</h2>
        {ticket.replies.length === 0 ? (
          <p>Nobody has replied yet.</p>
        ) : (
          <>
            <p className="hint">Replies are recorded here. They are not sent to the customer.</p>
            <ol className="entries">
              {ticket.replies.map((reply) => (
                <li key={reply.id}>
                  <p className="hint">
                    <Time value={reply.created_at} />
                  </p>
                  <UntrustedText>{reply.body}</UntrustedText>
                </li>
              ))}
            </ol>
          </>
        )}
      </section>
    </>
  );
}
