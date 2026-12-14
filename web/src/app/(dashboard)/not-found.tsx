import Link from "next/link";

import { HOME } from "@/lib/return-path";

export default function NotFound() {
  return (
    <div className="empty">
      <h1>Not found</h1>
      <p>It does not exist, or it belongs to another organisation.</p>
      <p>
        <Link href={HOME}>Go to the tickets</Link>
      </p>
    </div>
  );
}
