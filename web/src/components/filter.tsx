import Link from "next/link";

export interface FilterOption {
  label: string;
  href: string;
  selected: boolean;
}

export function Filter({ label, options }: { label: string; options: FilterOption[] }) {
  return (
    <nav aria-label={label} className="filter">
      <ul>
        {options.map((option) => (
          <li key={option.href}>
            <Link href={option.href} aria-current={option.selected ? "true" : undefined}>
              {option.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
