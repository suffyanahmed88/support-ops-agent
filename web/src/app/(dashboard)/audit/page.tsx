import type { Metadata } from "next";
import Link from "next/link";

import { Pager } from "@/components/pager";
import { Time } from "@/components/time";
import { Values } from "@/components/values";
import { ApiError } from "@/lib/api";
import { words } from "@/lib/labels";
import { single, withQuery } from "@/lib/query";
import { read } from "@/lib/session";
import type { AuditEntry } from "@/lib/types";
import { visibleText } from "@/lib/visible-text";

export const metadata: Metadata = { title: "Audit history" };

const PAGE_SIZE = 25;
const PAGES: Record<string, string> = { ticket: "/tickets", run: "/runs", approval: "/approvals" };

export default async function AuditPage({ searchParams }: PageProps<"/audit">) {
  const before = single((await searchParams).before);
  const path = withQuery("/v1/audit-log", { before, limit: String(PAGE_SIZE) });
  let entries: AuditEntry[];
  try {
    entries = await read<AuditEntry[]>(path);
  } catch (error) {
    if (error instanceof ApiError && error.status === 403) return <Denied />;
    throw error;
  }
  const last = entries.at(-1);
  return (
    <>
      <h1>Audit history</h1>
      <p className="hint">Entries can be added but not changed or removed by the application.</p>
      {entries.length === 0 ? (
        <p className="empty">There are no entries to show here.</p>
      ) : (
        <ol className="rows">
          {entries.map((entry) => (
            <li key={entry.id}>
              <Entry entry={entry} />
            </li>
          ))}
        </ol>
      )}
      <Pager
        newest={before ? "/audit" : null}
        older={
          last && entries.length === PAGE_SIZE
            ? withQuery("/audit", { before: String(last.id) })
            : null
        }
      />
    </>
  );
}

function Entry({ entry }: { entry: AuditEntry }) {
  const page = PAGES[entry.entity_type];
  const subject = words(entry.entity_type);
  return (
    <div className="main">
      <p className="meta">
        <strong>{entry.action}</strong>
        <span>
          by {entry.actor_name ? visibleText(entry.actor_name) : `the ${entry.actor_type}`}
        </span>
        <Time value={entry.occurred_at} />
        {page ? <Link href={`${page}/${entry.entity_id}`}>Open the {subject}</Link> : null}
      </p>
      <details>
        <summary>
          Details<span className="sr-only"> of {entry.action}</span>
        </summary>
        <Values
          value={{
            [subject]: entry.entity_id,
            ...(entry.request_id && { request: entry.request_id }),
            ...entry.details,
          }}
        />
      </details>
    </div>
  );
}

function Denied() {
  return (
    <div className="empty">
      <h1>Audit history</h1>
      <p>Reading the audit history needs the approver role or a higher one.</p>
    </div>
  );
}
