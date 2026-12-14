import { expect, it } from "vitest";

import { cost, provenance } from "./provenance";

it("names the provider and the model", () => {
  expect(provenance("anthropic/claude-opus-5-5")).toBe("Provider anthropic, model claude-opus-5-5");
  expect(provenance("openai-compatible/org/model")).toBe(
    "Provider openai-compatible, model org/model",
  );
});

it("does not pass a script off as a model", () => {
  expect(provenance("scripted")).toBe("Scripted provider, no model");
});

it("tells unknown from free and keeps small amounts exact", () => {
  expect(cost(null)).toBe("Cost unknown");
  expect(cost("nonsense")).toBe("Cost unknown");
  expect(cost("0E-10")).toBe("Estimated cost US$0.00");
  expect(cost("1.2E-7")).toBe("Estimated cost US$0.00000012");
  expect(cost("0.001235")).toBe("Estimated cost US$0.001235");
  expect(cost("12.500000")).toBe("Estimated cost US$12.50");
});
