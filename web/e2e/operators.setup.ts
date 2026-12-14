import { expect, test as setup } from "@playwright/test";

import { OPERATORS, signedInAs, signIn } from "./operators";

for (const name of OPERATORS) {
  setup(`sign in as ${name}`, async ({ page }) => {
    await page.goto("/login");
    await signIn(page, name);
    await expect(page.getByRole("heading", { name: "Tickets" })).toBeVisible();
    await page.context().storageState({ path: signedInAs(name) });
  });
}
