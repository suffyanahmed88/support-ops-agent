import type { Page } from "@playwright/test";

/** The accounts of the demo data, see backend/src/support_ops/seed.py. */
export const OPERATORS = ["viewer", "agent", "approver", "approver2", "agent@harbor"] as const;
export type OperatorName = (typeof OPERATORS)[number];

export const PASSWORD = "demo-password";
/** Operators belong to the first demo organisation unless their name says otherwise. */
export const emailOf = (name: string) =>
  name.includes("@") ? `${name}.example` : `${name}@lantern.example`;

/** Cookies saved by operators.setup.ts, for `test.use({ storageState })`. */
export const signedInAs = (name: OperatorName) => `test-results/sessions/${name}.json`;

export async function signIn(page: Page, name: string, password = PASSWORD): Promise<void> {
  await page.getByLabel("Email").fill(emailOf(name));
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}
