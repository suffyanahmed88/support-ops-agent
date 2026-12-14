import { defineConfig, devices } from "@playwright/test";

/**
 * Browser tests against the production build and the real API, with a scratch database and
 * the scripted provider. They need PostgreSQL and `npm run build`.
 */
export default defineConfig({
  testDir: "./e2e",
  // The tests share one database and one login rate limit.
  workers: 1,
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: "http://127.0.0.1:8101",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "sign in", testMatch: "operators.setup.ts" },
    {
      name: "chromium",
      testMatch: "*.spec.ts",
      dependencies: ["sign in"],
      use: { ...devices["Desktop Chrome"] },
    },
    // npm run screenshots
    ...(process.env.SCREENSHOTS
      ? [{ name: "screenshots", testMatch: "screenshots.ts", use: devices["Desktop Chrome"] }]
      : []),
  ],
  webServer: [
    {
      name: "api",
      command: "uv run python -m devtools.e2e_api",
      cwd: "../backend",
      url: "http://127.0.0.1:8100/readyz",
      timeout: 60_000,
      // A server that is already running could have other data.
      reuseExistingServer: false,
    },
    {
      name: "web",
      // E2E_DEV=1 saves the build while working. Some sign-in tests need the real one.
      command: process.env.E2E_DEV ? "npm run dev" : "npm start",
      url: "http://127.0.0.1:8101/login",
      timeout: 60_000,
      reuseExistingServer: false,
      env: {
        SUPPORTOPS_API_URL: "http://127.0.0.1:8100",
        SUPPORTOPS_STREAM_URL: "ws://127.0.0.1:8100",
      },
    },
  ],
});
