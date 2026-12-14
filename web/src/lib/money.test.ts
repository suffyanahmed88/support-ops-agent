import { expect, it } from "vitest";

import { money } from "./money";

it("uses the number of decimals of the currency", () => {
  expect(money(8_900, "USD")).toBe("USD 89.00");
  expect(money(1, "EUR")).toBe("EUR 0.01");
  expect(money(123_456, "JPY")).toBe("JPY 123,456");
  expect(money(1_234, "KWD")).toBe("KWD 1.234");
});

it.each([undefined, null, "8900", 89.5, Number.NaN, 2 ** 60])("refuses %j", (value) => {
  expect(money(value, "USD")).toBeNull();
});
