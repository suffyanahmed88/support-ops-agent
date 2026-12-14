"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const links = [
  { href: "/tickets", label: "Tickets" },
  { href: "/approvals", label: "Approvals" },
];

const AUDIT = { href: "/audit", label: "Audit history" };

export function Navigation({ showAudit }: { showAudit: boolean }) {
  const pathname = usePathname();
  return (
    <nav aria-label="Main">
      <ul>
        {(showAudit ? [...links, AUDIT] : links).map(({ href, label }) => (
          <li key={href}>
            <Link
              href={href}
              aria-current={
                pathname === href ? "page" : pathname.startsWith(`${href}/`) || undefined
              }
            >
              {label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
