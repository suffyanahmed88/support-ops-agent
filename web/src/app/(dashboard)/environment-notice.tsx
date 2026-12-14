import type { Environment } from "@/lib/types";

/** Nobody should mistake a demonstration for a model at work, or a sandbox for real money. */
export function EnvironmentNotice({ environment }: { environment: Environment }) {
  if (!environment.model_is_scripted && !environment.payments_are_simulated) return null;
  return (
    <aside className="environment" aria-label="About this installation">
      {environment.model_is_scripted && (
        <p>
          <strong>Scripted provider.</strong> New runs follow a fixed script. No AI model is called.
        </p>
      )}
      {environment.payments_are_simulated && (
        <p>
          <strong>Payments are simulated.</strong> Refunds go to a sandbox and move no money.
        </p>
      )}
    </aside>
  );
}
