"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const links = [
  { href: "/tickets", label: "Tickets" },
  { href: "/approvals", label: "Approvals" },
];

export function Navigation() {
  const pathname = usePathname();
  return (
    <nav aria-label="Main">
      <ul>
        {links.map(({ href, label }) => (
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
