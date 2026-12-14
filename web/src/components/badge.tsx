export type Tone = "plain" | "good" | "warn" | "bad" | "info";

export function Badge({ tone, children }: { tone: Tone; children: React.ReactNode }) {
  return <span className={tone === "plain" ? "badge" : `badge badge-${tone}`}>{children}</span>;
}
