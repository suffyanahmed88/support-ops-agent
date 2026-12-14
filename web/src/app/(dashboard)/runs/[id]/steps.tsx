import { Badge } from "@/components/badge";
import { UntrustedText } from "@/components/untrusted";
import { Values } from "@/components/values";
import { CALL_STATUS, policyOutcome } from "@/lib/labels";
import { cost, count, provenance } from "@/lib/provenance";
import type { Step, ToolCall } from "@/lib/types";
import { visibleText } from "@/lib/visible-text";

export function Steps({ steps }: { steps: Step[] }) {
  if (steps.length === 0) return <p>The agent has not answered yet.</p>;
  return (
    <ol className="steps">
      {steps.map((step) => (
        <li key={step.position} className="card">
          <h3>Step {step.position + 1}</h3>
          <p className="hint facts">
            <span>{provenance(visibleText(step.provider))}</span>
            <span>
              {count(step.input_tokens)} tokens in, {count(step.output_tokens)} out
            </span>
            <span>{cost(step.cost_usd)}</span>
          </p>
          {step.text && <UntrustedText>{step.text}</UntrustedText>}
          {step.tool_calls.map((call) => (
            <Call key={call.id} call={call} />
          ))}
        </li>
      ))}
    </ol>
  );
}

function Call({ call }: { call: ToolCall }) {
  const [label, tone] = CALL_STATUS[call.status];
  return (
    <div className="call">
      <p className="meta">
        <strong>{visibleText(call.tool_name)}</strong>
        <Badge tone={tone}>{label}</Badge>
        {call.policy_outcome && (
          <span className="hint">
            Policy: {policyOutcome(call.policy_outcome)} ({call.policy_rule})
          </span>
        )}
      </p>
      <Values value={call.arguments} empty="No arguments" />
      {call.result && (
        <details>
          <summary>Result</summary>
          <Values value={call.result} />
        </details>
      )}
    </div>
  );
}
