import { type Page, test } from "@playwright/test";

import { signIn } from "./operators";

/**
 * Takes the pictures in docs/images from the running application with its demo data:
 * `SCREENSHOTS=1 npm run screenshots`.
 */
test("pictures for the README", async ({ browser }) => {
  const desktop = { viewport: { width: 1180, height: 820 }, deviceScaleFactor: 1.5 };
  const page = await (await browser.newContext(desktop)).newPage();
  await page.goto("/login");
  await signIn(page, "approver");

  await page.getByRole("link", { name: "Lamp stopped working" }).click();
  await page.getByRole("button", { name: "Start the agent" }).click();
  await page.getByText("is waiting for a person").waitFor();
  await page.getByRole("link", { name: "Review the held action" }).click();
  await page.getByRole("heading", { name: "Refund USD 89.00" }).waitFor();
  await shoot(page, "approval");

  const phone = await browser.newContext({
    viewport: { width: 390, height: 780 },
    deviceScaleFactor: 2,
    storageState: await page.context().storageState(),
  });
  const small = await phone.newPage();
  await small.goto("/approvals");
  await small.getByRole("link", { name: "Refund USD 89.00" }).waitFor();
  await shoot(small, "approvals-phone", false);

  await page.getByRole("link", { name: "See what the agent did" }).click();
  await page.getByText("Live.").waitFor();
  await shoot(page, "run");
});

async function shoot(page: Page, name: string, fullPage = true): Promise<void> {
  await page.screenshot({ path: `../docs/images/${name}.png`, fullPage });
}
