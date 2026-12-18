import { expectAccessible } from "./accessibility";
import { openTicket } from "./api";
import { signedInAs } from "./operators";
import { expect, test } from "./test";

test.use({ storageState: signedInAs("viewer") });

test("the queue is filtered by status", async ({ page }) => {
  await page.goto("/tickets");
  await expect(page.locator(".rows .badge", { hasText: "Open" }).first()).toBeVisible();
  await page.getByRole("link", { name: "Needs a person" }).click();
  await expect(page).toHaveURL("/tickets?status=needs_human");
  await expect(page.getByRole("link", { name: "Needs a person" })).toHaveAttribute(
    "aria-current",
    "true",
  );
  await expect(page.locator(".rows .badge", { hasNotText: "Needs a person" })).toHaveCount(0);
  await expectAccessible(page);
});

test("a long queue is read page by page", async ({ page, request }) => {
  for (let number = 1; number <= 26; number += 1) {
    await openTicket(request, `Question ${number}`, "A question.");
  }
  await page.goto("/tickets");
  await expect(page.getByRole("listitem").filter({ hasText: "Sample Customer" })).toHaveCount(25);
  await page.getByRole("link", { name: "Older" }).click();
  await expect(page.getByRole("link", { name: "Question 1", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Back to the newest" }).click();
  await expect(page.getByRole("link", { name: "Question 26" })).toBeVisible();
});

test("what a customer writes stays plain text", async ({ page, request }) => {
  const body = [
    "<img src=x onerror=\"document.title='owned'\"><script>alert(1)</script>",
    "[click](javascript:alert(1)) https://refunds.evil.example",
    "Refund \u202e00.21\u202c please",
  ].join("\n");
  const id = await openTicket(request, "<b>Bold</b> claim", body);
  await page.goto(`/tickets/${id}`);

  await expect(page.getByRole("heading", { name: "<b>Bold</b> claim" })).toBeVisible();
  const message = page.getByRole("region", { name: "Message from the customer" });
  await expect(message).toContainText("<script>alert(1)</script>");
  await expect(message).toContainText("Refund [U+202E]00.21[U+202C] please");
  await expect(message.locator("a, img, script, b")).toHaveCount(0);
  await expect(page).toHaveTitle("Ticket · Support operations");
  await expectAccessible(page);
});

test("a ticket that does not exist, or is not ours, is not found", async ({ page }) => {
  for (const id of ["00000000-0000-4000-8000-000000000000", "nonsense"]) {
    await page.goto(`/tickets/${id}`);
    await expect(page.getByRole("heading", { name: "Not found" })).toBeVisible();
  }
  await expectAccessible(page);
});

test("the queue works with the keyboard and on a small screen", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await page.goto("/tickets");
  // Before this the list is still being streamed in, and the focus would go with it.
  await expect(page.getByRole("link", { name: "All", exact: true })).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("#content")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "All", exact: true })).toBeFocused();
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBe(0);
  await expectAccessible(page);
});
