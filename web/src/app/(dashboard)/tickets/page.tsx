import type { Metadata } from "next";
import Link from "next/link";

import { Badge } from "@/components/badge";
import { Filter } from "@/components/filter";
import { Pager } from "@/components/pager";
import { Time } from "@/components/time";
import { TICKET_STATUS } from "@/lib/labels";
import { oneOf, single, withQuery } from "@/lib/query";
import { read } from "@/lib/session";
import type { TicketPage, TicketStatus } from "@/lib/types";
import { visibleText } from "@/lib/visible-text";

export const metadata: Metadata = { title: "Tickets" };

const STATUSES = Object.keys(TICKET_STATUS) as TicketStatus[];

export default async function TicketsPage({ searchParams }: PageProps<"/tickets">) {
  const query = await searchParams;
  const status = oneOf(query.status, STATUSES);
  const before = single(query.before);
  const tickets = await read<TicketPage>(withQuery("/v1/tickets", { status, before, limit: "25" }));
  return (
    <>
      <h1>Tickets</h1>
      <Filter
        label="Filter by status"
        options={[
          { label: "All", href: "/tickets", selected: !status },
          ...STATUSES.map((value) => ({
            label: TICKET_STATUS[value][0],
            href: withQuery("/tickets", { status: value }),
            selected: value === status,
          })),
        ]}
      />
      {tickets.items.length === 0 ? (
        <p className="empty">
          {before ? "There are no older tickets." : "There are no tickets to show here."}
        </p>
      ) : (
        <ul className="rows">
          {tickets.items.map((ticket) => {
            const [label, tone] = TICKET_STATUS[ticket.status];
            return (
              <li key={ticket.id}>
                <span className="main">
                  <Link href={`/tickets/${ticket.id}`}>{visibleText(ticket.subject)}</Link>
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
      <Pager
        newest={before ? withQuery("/tickets", { status }) : null}
        older={tickets.next && withQuery("/tickets", { status, before: tickets.next })}
      />
    </>
  );
}
