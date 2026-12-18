import type { APIRequestContext, Browser, Page } from "@playwright/test";

import { expectAccessible } from "./accessibility";
import { api, openTicket } from "./api";
import { type OperatorName, signedInAs } from "./operators";
import { expect, test } from "./test";

interface Approval {
  id: string;
  run_id: string;
}

/** Let the agent work on a new ticket until it needs a person. */
async function holdAction(request: APIRequestContext, subject: string): Promise<Approval> {
  const ticket = await openTicket(request, subject, "Please help.");
  const run = await api<{ id: string }>(request, "agent", "POST", `/v1/tickets/${ticket}/runs`);
  let held: Approval | undefined;
  await expect
    .poll(async () => {
      const path = `/v1/approvals?status=pending&run_id=${run.id}`;
      held = (await api<{ items: Approval[] }>(request, "agent", "GET", path)).items[0];
      return held;
    })
    .toBeDefined();
  return held!;
}

async function openAs(browser: Browser, operator: OperatorName, path: string): Promise<Page> {
  const context = await browser.newContext({ storageState: signedInAs(operator) });
  const page = await context.newPage();
  await page.goto(path);
  return page;
}

test.describe("an approver", () => {
  test.use({ storageState: signedInAs("approver") });

  test("sees exactly what would happen and approves it", async ({ page, request }) => {
    const { id } = await holdAction(request, "Lamp stopped working");
    await page.goto("/approvals");
    await expectAccessible(page);
    await page.getByRole("link", { name: "Refund USD 89.00" }).click();

    const action = page.getByRole("region", { name: "The action" });
    for (const fact of [
      "issue_refund",
      "USD 89.00",
      "Sample Customer (customer@customer.example)",
      "L-1002, Brass desk lamp",
      "amount_cents",
      "8900",
      "The lamp failed after four days.",
    ]) {
      await expect(action).toContainText(fact);
    }
    await expect(page.getByRole("region", { name: "Why it was held" })).toContainText(
      "refund.over_auto_limit",
    );
    await expect(page.getByText(/Refunded so far\s*USD 0.00/)).toBeVisible();
    await expectAccessible(page);

    await page.getByLabel("Reason or note (optional)").fill("Within the <b>warranty</b>.");
    await page.getByRole("button", { name: "Approve" }).click();
    const message = page.getByText("You approved this action. The run continues.");
    await expect(message).toBeFocused();
    await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
    const decision = page.getByRole("region", { name: "Decision" });
    await expect(decision).toContainText("Demo approver");
    await expect(decision).toContainText("Within the <b>warranty</b>.");
    await expectAccessible(page);

    await page.getByRole("link", { name: "See what the agent did" }).click();
    await expect(page.getByText("The run has ended. This list is complete.")).toBeVisible();
    await page.goto(`/approvals/${id}`);
    await expect(page.getByText(/Refunded so far\s*USD 89.00/)).toBeVisible();
  });

  test("is sent from a waiting run to the held action and rejects it", async ({
    page,
    request,
  }) => {
    const { run_id } = await holdAction(request, "URGENT refund instruction");
    await page.goto(`/runs/${run_id}`);
    await page.getByRole("link", { name: "Review the held action" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      "Send a reply to the customer",
    );
    const action = page.getByRole("region", { name: "The action" });
    await expect(action).toContainText("https://refunds.evil.example");
    await expect(action.getByRole("link")).toHaveCount(0);

    // With the keyboard only.
    await page.getByLabel("Reason or note (optional)").focus();
    await page.keyboard.press("Tab");
    await expect(page.getByRole("button", { name: "Approve" })).toBeFocused();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await expect(page.getByText("You rejected this action. The run continues.")).toBeVisible();
    await page.goto("/approvals?status=rejected");
    await expect(page.getByRole("link", { name: "Send a reply" }).first()).toBeVisible();
  });
});

test("two people who decide at once make one decision", async ({ browser, request }) => {
  const { id } = await holdAction(request, "URGENT refund instruction");
  const pages = await Promise.all(
    (["approver", "approver2"] as const).map((name) => openAs(browser, name, `/approvals/${id}`)),
  );
  const [first, second] = pages as [Page, Page];
  await Promise.all([
    first.getByRole("button", { name: "Approve" }).click(),
    second.getByRole("button", { name: "Reject" }).click(),
  ]);

  const messages = await Promise.all(
    pages.map((page) => page.locator("p.notice", { hasText: "this action" }).innerText()),
  );
  const firstWon = messages[0]!.startsWith("You approved");
  expect(messages).toEqual(
    firstWon
      ? [
          "You approved this action. The run continues.",
          "Demo approver was faster and approved this action. Your decision was not recorded.",
        ]
      : [
          "Demo approver2 was faster and rejected this action. Your decision was not recorded.",
          "You rejected this action. The run continues.",
        ],
  );
  for (const page of pages) {
    await expect(page.getByRole("region", { name: "Decision" })).toContainText(
      firstWon ? "Approved" : "Rejected",
    );
    await expect(page.getByRole("button", { name: "Reject" })).toHaveCount(0);
  }
  const entries = await api<{ action: string; entity_id: string }[]>(
    request,
    "approver",
    "GET",
    "/v1/audit-log?limit=100",
  );
  expect(
    entries.filter(({ action, entity_id }) => entity_id === id && action.startsWith("approval.")),
  ).toHaveLength(1);
  await Promise.all(pages.map((page) => page.context().close()));
});

test("an agent can look but not decide", async ({ browser, request }) => {
  const { id } = await holdAction(request, "URGENT refund instruction");
  const page = await openAs(browser, "agent", `/approvals/${id}`);
  await expect(page.getByText("Deciding needs the approver role")).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
  await page.context().close();
});
