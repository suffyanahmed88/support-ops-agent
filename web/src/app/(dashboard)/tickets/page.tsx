import type { Metadata } from "next";

import { Badge } from "@/components/badge";
import { Time } from "@/components/time";
import { TICKET_STATUS } from "@/lib/labels";
import { asOperator } from "@/lib/session";
import type { TicketPage } from "@/lib/types";
import { visibleText } from "@/lib/visible-text";

export const metadata: Metadata = { title: "Tickets" };

export default async function TicketsPage() {
  const tickets = await asOperator<TicketPage>("/v1/tickets?limit=50");
  return (
    <>
      <h1>Tickets</h1>
      {tickets.items.length === 0 ? (
        <p className="empty">There are no tickets.</p>
      ) : (
        <ul className="rows">
          {tickets.items.map((ticket) => {
            const [label, tone] = TICKET_STATUS[ticket.status];
            return (
              <li key={ticket.id}>
                <span className="main">
                  <strong>{visibleText(ticket.subject)}</strong>
                  <span className="hint">
                    {visibleText(ticket.customer_name)}, <Time value={ticket.created_at} />
                  </span>
                </span>
                <Badge tone={tone}>{label}</Badge>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}
