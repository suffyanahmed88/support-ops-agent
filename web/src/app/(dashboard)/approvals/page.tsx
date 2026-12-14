import type { Metadata } from "next";
import Link from "next/link";

import { Badge } from "@/components/badge";
import { Filter } from "@/components/filter";
import { Pager } from "@/components/pager";
import { Time } from "@/components/time";
import { actionTitle } from "@/lib/approval";
import { APPROVAL_STATUS } from "@/lib/labels";
import { oneOf, single, withQuery } from "@/lib/query";
import { read } from "@/lib/session";
import type { ApprovalPage } from "@/lib/types";
import { visibleText } from "@/lib/visible-text";

export const metadata: Metadata = { title: "Approvals" };

const FILTERS = ["pending", "approved", "rejected", "all"] as const;

export default async function ApprovalsPage({ searchParams }: PageProps<"/approvals">) {
  const query = await searchParams;
  const filter = oneOf(query.status, FILTERS) ?? "pending";
  const before = single(query.before);
  const status = filter === "all" ? undefined : filter;
  const approvals = await read<ApprovalPage>(
    withQuery("/v1/approvals", { status, before, limit: "25" }),
  );
  const inAddress = filter === "pending" ? undefined : filter;
  return (
    <>
      <h1>Approvals</h1>
      <Filter
        label="Filter by status"
        options={FILTERS.map((value) => ({
          label: value === "all" ? "All" : APPROVAL_STATUS[value][0],
          href: withQuery("/approvals", { status: value === "pending" ? undefined : value }),
          selected: value === filter,
        }))}
      />
      {approvals.items.length === 0 ? (
        <p className="empty">
          {filter === "pending" && !before
            ? "Nothing is waiting for a decision."
            : "There is nothing to show here."}
        </p>
      ) : (
        <ul className="rows">
          {approvals.items.map((approval) => {
            const [label, tone] = APPROVAL_STATUS[approval.status];
            return (
              <li key={approval.id}>
                <span className="main">
                  <Link href={`/approvals/${approval.id}`}>
                    {visibleText(actionTitle(approval))}
                  </Link>
                  <span>
                    {visibleText(approval.customer_name)}: {visibleText(approval.ticket_subject)}
                  </span>
                  <span className="hint">
                    <Time value={approval.created_at} />
                  </span>
                </span>
                <Badge tone={tone}>{label}</Badge>
              </li>
            );
          })}
        </ul>
      )}
      <Pager
        newest={before ? withQuery("/approvals", { status: inAddress }) : null}
        older={
          approvals.next && withQuery("/approvals", { status: inAddress, before: approvals.next })
        }
      />
    </>
  );
}
