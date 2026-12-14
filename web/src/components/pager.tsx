import Link from "next/link";

/** Lists are newest first and continue after the last entry, so new entries shift nothing. */
export function Pager({ newest, older }: { newest: string | null; older: string | null }) {
  if (!newest && !older) return null;
  return (
    <nav aria-label="Pages" className="pager">
      {newest && <Link href={newest}>Back to the newest</Link>}
      {older && <Link href={older}>Older</Link>}
    </nav>
  );
}
