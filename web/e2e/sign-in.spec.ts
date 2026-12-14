import { test as plainTest } from "@playwright/test";

import { expectAccessible } from "./accessibility";
import { signedInAs, signIn } from "./operators";
import { expect, test } from "./test";

const COOKIE = "__Host-supportops_session";

test("a visitor signs in and comes back to the page they asked for", async ({ page, context }) => {
  await page.goto("/tickets?status=open");
  await expect(page).toHaveURL("/login?next=%2Ftickets%3Fstatus%3Dopen");
  await expectAccessible(page);
  await signIn(page, "agent");
  await expect(page).toHaveURL("/tickets?status=open");
  await expect(page.getByText("Scripted provider.")).toBeVisible();
  await expect(page.getByText("Payments are simulated.")).toBeVisible();
  await expectAccessible(page);

  const cookie = (await context.cookies()).find(({ name }) => name === COOKIE);
  expect(cookie).toMatchObject({ httpOnly: true, secure: true, sameSite: "Lax", path: "/" });
  const readable = await page.evaluate(() =>
    JSON.stringify([document.cookie, { ...localStorage }, { ...sessionStorage }]),
  );
  expect(readable).toBe('["",{},{}]');
  expect(await page.content()).not.toContain(cookie?.value);
});

test("a wrong password is refused without saying what was wrong", async ({ page }) => {
  await page.goto("/login");
  await signIn(page, "nobody", "wrong");
  await expect(page.getByText("The email or password is incorrect.")).toBeVisible();
  await expect(page.getByLabel("Email")).toHaveValue("nobody@lantern.example");
  await expectAccessible(page);
});

test("repeated attempts are slowed down", async ({ page }) => {
  await page.goto("/login");
  for (let attempt = 0; attempt < 5; attempt += 1) {
    await signIn(page, "guessed", `wrong-${attempt}`);
    await expect(page.getByText("The email or password is incorrect.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Sign in" })).toBeEnabled();
  }
  await signIn(page, "guessed", "wrong-again");
  await expect(page.getByText(/Too many attempts. Try again in \d+ seconds./)).toBeVisible();
});

test("signing out ends the session for copies of the cookie too", async ({ page, context }) => {
  await page.goto("/login");
  await signIn(page, "admin");
  await expect(page.getByRole("heading", { name: "Tickets" })).toBeVisible();
  const copied = await context.cookies();

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL("/login");
  expect(await context.cookies()).toEqual([]);

  await context.addCookies(copied);
  await page.goto("/tickets");
  await expect(page).toHaveURL("/login?expired=1");
  await expect(page.getByText("Your session has ended.")).toBeVisible();
});

test("a link cannot send somebody to another site after signing in", async ({ page }) => {
  await page.goto("/login?next=//evil.example/");
  await expect(page.locator('input[name="next"]')).toHaveValue("/tickets");
});

test.describe("requests from elsewhere", () => {
  test.use({ storageState: signedInAs("agent") });
  plainTest.use({ storageState: signedInAs("agent") });

  // Without the console check, because the page reports the request that is cut off here.
  plainTest("another site cannot trigger an action", async ({ page }) => {
    await page.goto("/tickets");
    const submitted = page.waitForRequest((request) => request.method() === "POST");
    // Record the genuine request and keep it from arriving.
    await page.route("**/*", (route) =>
      route.request().method() === "POST" ? route.abort() : route.continue(),
    );
    await page.getByRole("button", { name: "Sign out" }).click();
    const action = await submitted;
    const headers = { ...(await action.allHeaders()) };
    for (const name of Object.keys(headers)) if (name.startsWith(":")) delete headers[name];

    const response = await page.request.post(action.url(), {
      headers: { ...headers, origin: "https://evil.example" },
      data: action.postDataBuffer() ?? undefined,
    });
    expect(response.status()).toBeGreaterThanOrEqual(400);
    await page.unrouteAll();
    await page.reload();
    await expect(page.getByRole("heading", { name: "Tickets" })).toBeVisible();
  });

  test("pages cannot be framed and run only their own scripts", async ({ page }) => {
    const response = await page.goto("/tickets");
    const policy = (await response?.headerValue("content-security-policy")) ?? "";
    expect(policy).toContain("frame-ancestors 'none'");
    expect(policy).toMatch(/script-src 'self' 'nonce-[^']+' 'strict-dynamic';/);
    expect(policy).not.toContain("unsafe");
    expect(await response?.headerValue("x-powered-by")).toBeNull();
  });
});
