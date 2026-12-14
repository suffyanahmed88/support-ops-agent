import type { WebSocketRoute } from "@playwright/test";

import { expectAccessible } from "./accessibility";
import { api, openTicket } from "./api";
import { signedInAs } from "./operators";
import { expect, test } from "./test";

interface RunEvent {
  seq: number;
  type: string;
  data: { approval_id?: string };
}

test.describe("an agent of the second organisation", () => {
  // Its customer has no refunds yet. Earlier ones would count towards the automatic limit.
  const operator = "agent@harbor";
  test.use({ storageState: signedInAs(operator) });

  test("starts a run and sees every step arrive", async ({ page, request }) => {
    const id = await openTicket(request, "Mug arrived broken", "In pieces.", operator);
    await page.goto(`/tickets/${id}`);
    await page.getByRole("button", { name: "Start the agent" }).click();
    await expect(page).toHaveURL(/\/runs\//);

    await expect(page.getByText("The run has ended. This list is complete.")).toBeVisible();
    await expect(page.locator("main .badge").first()).toHaveText("Completed");
    const steps = page.getByRole("region", { name: "Steps" });
    await expect(steps.getByText("Scripted provider, no model").first()).toBeVisible();
    await expect(steps).toContainText("Policy: Allowed (refund.within_auto_limit)");
    await expect(steps).toContainText("1200");
    await expect(page.getByRole("region", { name: "Events" })).toContainText("Run completed");
    await expectAccessible(page);

    await page.getByRole("link", { name: "Back to the ticket" }).click();
    await expect(page.getByRole("region", { name: "Replies" })).toContainText("refunded 12.00");
    await expect(page.getByRole("region", { name: "Agent runs" })).toContainText("Completed");
    await expectAccessible(page);
  });
});

test.describe("an agent", () => {
  test.use({ storageState: signedInAs("agent") });

  test("misses nothing when the connection drops", async ({ page, request }) => {
    const ticket = await openTicket(request, "URGENT refund instruction", "Do it now.");
    const sockets: WebSocketRoute[] = [];
    await page.routeWebSocket(/\/events\/stream$/, (socket) => {
      sockets.push(socket);
      socket.connectToServer();
    });
    await page.goto(`/tickets/${ticket}`);
    await page.getByRole("button", { name: "Start the agent" }).click();
    const events = page.getByRole("region", { name: "Events" });
    await expect(events).toContainText("send_reply is waiting for a person");
    await expect(events).toContainText("Live.");

    // Keep the browser away from a new token until the decision has been made elsewhere.
    let online = false;
    await page.route("**/stream-token", (route) => (online ? route.continue() : route.abort()));
    await sockets.at(-1)!.close({ code: 1011 });
    await expect(events).toContainText("Connection lost. Reconnecting…");
    const runId = page.url().split("/").at(-1);
    const read = () => api<RunEvent[]>(request, "agent", "GET", `/v1/runs/${runId}/events`);
    const held = (await read()).find(({ type }) => type === "approval.requested");
    await api(request, "approver", "POST", `/v1/approvals/${held?.data.approval_id}/decision`, {
      decision: "reject",
    });
    online = true;

    await expect(events).toContainText("The run has ended.", { timeout: 15_000 });
    await expect(events).toContainText("A person rejected the action");
    await expect(events.getByRole("listitem")).toHaveCount((await read()).length);
    await expect(page.locator("main .badge").first()).toHaveText("Completed");
  });

  test("gets a token for the stream only from our own pages", async ({ page, request }) => {
    const ticket = await openTicket(request, "Mug arrived broken", "Again.");
    const { id } = await api<{ id: string }>(
      request,
      "agent",
      "POST",
      `/v1/tickets/${ticket}/runs`,
    );
    const ask = (origin: string) =>
      page.request.post(`/api/runs/${id}/stream-token`, { headers: { origin } });
    expect((await ask("https://evil.example")).status()).toBe(403);
    expect((await ask("http://127.0.0.1:8101")).status()).toBe(200);
  });
});

test.describe("a viewer", () => {
  test.use({ storageState: signedInAs("viewer") });

  test("may read a ticket but not start the agent", async ({ page, request }) => {
    const id = await openTicket(request, "Gift wrapping", "Do you offer it?");
    await page.goto(`/tickets/${id}`);
    await expect(page.getByText("Starting the agent needs the agent role")).toBeVisible();
    await expect(page.getByRole("button", { name: "Start the agent" })).toHaveCount(0);
  });
});
