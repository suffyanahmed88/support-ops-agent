import type { Metadata } from "next";
import Link from "next/link";

import { Badge } from "@/components/badge";
import { Time } from "@/components/time";
import { UntrustedText } from "@/components/untrusted";
import { Values } from "@/components/values";
import { actionTitle, refundAmount } from "@/lib/approval";
import { APPROVAL_STATUS } from "@/lib/labels";
import { money } from "@/lib/money";
import { currentOperator, hasRole, read } from "@/lib/session";
import type { Approval } from "@/lib/types";
import { visibleText } from "@/lib/visible-text";

import { Decision } from "./decision";

export const metadata: Metadata = { title: "Approval" };

export default async function ApprovalPage({ params }: PageProps<"/approvals/[id]">) {
  const id = encodeURIComponent((await params).id);
  const [approval, operator] = await Promise.all([
    read<Approval>(`/v1/approvals/${id}`),
    currentOperator(),
  ]);
  const [label, tone] = APPROVAL_STATUS[approval.status];
  const pending = approval.status === "pending";
  return (
    <>
      <p>
        <Link href="/approvals">All approvals</Link>
      </p>
      <h1>{visibleText(actionTitle(approval))}</h1>
      <p className="meta">
        <Badge tone={tone}>{label}</Badge>
        <span>
          Held <Time value={approval.created_at} />
        </span>
      </p>

      <section className="card" aria-labelledby="action">
        <h2 id="action">The action</h2>
        <dl className="values">
          <Fact name="Tool">{visibleText(approval.tool_name)}</Fact>
          {approval.tool_name === "issue_refund" && (
            <Fact name="Amount">
              <strong>{refundAmount(approval) ?? "Not a valid amount"}</strong>
            </Fact>
          )}
          <Fact name="Customer">
            {visibleText(approval.customer_name)} ({visibleText(approval.customer_email)})
          </Fact>
          <OrderFacts approval={approval} />
        </dl>
        <h3>Arguments as the agent proposed them</h3>
        <Values value={approval.proposed_arguments} />
        {approval.edited && (
          <>
            <h3>Arguments as the approver changed them</h3>
            <Values value={approval.final_arguments} />
          </>
        )}
      </section>

      <section className="card" aria-labelledby="why">
        <h2 id="why">Why it was held</h2>
        <dl className="values">
          <Fact name="Policy rule">{approval.policy_rule ?? "Not recorded"}</Fact>
          <Fact name="Reason">{approval.reason}</Fact>
          <Fact name="Ticket">
            <Link href={`/tickets/${approval.ticket_id}`}>
              {visibleText(approval.ticket_subject)}
            </Link>
          </Fact>
          <Fact name="Agent run">
            <Link href={`/runs/${approval.run_id}`}>See what the agent did</Link>
          </Fact>
        </dl>
      </section>

      <section className="card" aria-labelledby="decision">
        <h2 id="decision">Decision</h2>
        {!pending && (
          <dl className="values">
            <Fact name="Decision">
              {label}
              {approval.edited && ", with changed arguments"}
            </Fact>
            <Fact name="By">{visibleText(approval.decided_by_name ?? "Unknown")}</Fact>
            {approval.decided_at && (
              <Fact name="At">
                <Time value={approval.decided_at} />
              </Fact>
            )}
            {approval.note && (
              <Fact name="Note">
                <UntrustedText>{approval.note}</UntrustedText>
              </Fact>
            )}
          </dl>
        )}
        {hasRole(operator, "approver") ? (
          <Decision approvalId={approval.id} pending={pending} />
        ) : (
          pending && <p className="hint">Deciding needs the approver role or a higher one.</p>
        )}
      </section>
    </>
  );
}

/** Facts from the database, next to what the model claims in its arguments. */
function OrderFacts({ approval: { order, currency, tool_name } }: { approval: Approval }) {
  if (!order) {
    if (tool_name !== "issue_refund") return null;
    return <Fact name="Order">This customer has no such order.</Fact>;
  }
  return (
    <>
      <Fact name="Order">
        {visibleText(order.number)}, {visibleText(order.description)}
      </Fact>
      <Fact name="Ordered">
        <Time value={order.placed_at} />
      </Fact>
      <Fact name="Order total">{money(order.total_cents, currency)}</Fact>
      <Fact name="Refunded so far">{money(order.refunded_cents, currency)}</Fact>
    </>
  );
}

function Fact({ name, children }: { name: string; children: React.ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}
