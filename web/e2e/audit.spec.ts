import { expectAccessible } from "./accessibility";
import { api, openTicket } from "./api";
import { signedInAs } from "./operators";
import { expect, test } from "./test";

test.describe("an approver", () => {
  test.use({ storageState: signedInAs("approver") });

  test("reads who did what, page by page", async ({ page, request }) => {
    const ticket = await openTicket(request, "Gift wrapping", "Do you offer it?");
    await api(request, "agent", "POST", `/v1/tickets/${ticket}/runs`);
    await page.goto("/tickets");
    await page.getByRole("link", { name: "Audit history" }).click();
    const entry = page.getByRole("listitem").filter({ hasText: "run.queued" }).first();
    await expect(entry).toContainText("by Demo agent");
    await entry.getByText("Details").click();
    await expect(entry).toContainText(ticket);
    await expectAccessible(page);
    await entry.getByRole("link", { name: "Open the run" }).click();
    await expect(page.getByRole("heading", { name: "Agent run" })).toBeVisible();

    for (let number = 0; number < 25; number += 1) {
      await openTicket(request, `Audited ${number}`, "A question.");
    }
    await page.goto("/audit");
    await page.getByRole("link", { name: "Older" }).click();
    await expect(page).toHaveURL(/before=\d+/);
    await expect(page.getByText("run.queued").first()).toBeVisible();
  });
});

test.describe("a viewer", () => {
  test.use({ storageState: signedInAs("viewer") });

  test("is told that the audit history needs another role", async ({ page }) => {
    await page.goto("/audit");
    await expect(page.getByText("needs the approver role")).toBeVisible();
    await expect(page.getByRole("link", { name: "Audit history" })).toHaveCount(0);
    await expectAccessible(page);
  });
});
