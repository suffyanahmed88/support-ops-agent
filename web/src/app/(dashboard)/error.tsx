"use client";

export default function DashboardError({ error, retry }: { error: unknown; retry: () => void }) {
  const digest = error instanceof Error && "digest" in error ? String(error.digest) : null;
  return (
    <div className="empty" role="alert">
      <h1>This page could not be loaded</h1>
      <p>The API may be down or restarting. Runs and decisions are not affected by this page.</p>
      <p>
        <button type="button" className="button" onClick={retry}>
          Try again
        </button>
      </p>
      {digest && <p className="hint">Reference for the server log: {digest}</p>}
    </div>
  );
}
