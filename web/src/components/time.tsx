/** Always UTC, so that everybody who discusses a decision reads the same time. */
export function Time({ value }: { value: string }) {
  const iso = new Date(value).toISOString();
  return <time dateTime={iso}>{`${iso.slice(0, 10)} ${iso.slice(11, 19)} UTC`}</time>;
}
