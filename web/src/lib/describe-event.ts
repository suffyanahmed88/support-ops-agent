import { policyOutcome, words } from "./labels";
import type { RunEvent } from "./types";
import { visibleText } from "./visible-text";

/** One line about an event. Text that came from the model is shown as it is. */
export function describeEvent({ type, data }: RunEvent): string {
  const text = (name: string): string => {
    const value = data[name];
    return typeof value === "string" ? visibleText(value) : "";
  };
  const tool = text("tool");
  switch (type) {
    case "run.queued":
      return "Run queued";
    case "run.started":
      return "Run started";
    case "run.resumed":
      return "Run continued";
    case "run.recovered":
      return "Run taken over after its worker stopped";
    case "run.retry_scheduled":
      return `Trying again later: ${words(text("reason"))}`;
    case "run.completed":
      return "Run completed";
    case "run.failed":
      return `Run failed: ${words(text("reason"))}`;
    case "model.responded": {
      const tools = Array.isArray(data.tools) ? data.tools.map(String).map(visibleText) : [];
      // The API counts from 0, people do not.
      return `Step ${Number(data.step) + 1} proposed ${tools.join(", ") || "no action"}`;
    }
    case "policy.decided":
      return `Policy for ${tool}: ${policyOutcome(text("outcome"))} (${text("rule")})`;
    case "approval.requested":
      return `${tool} is waiting for a person: ${text("reason")}`;
    case "approval.decided":
      return `A person ${words(text("decision"))} the action${data.edited ? " after editing it" : ""}`;
    default:
      return type.startsWith("tool.")
        ? `${tool}: ${words(type.slice("tool.".length))}`
        : visibleText(type);
  }
}
