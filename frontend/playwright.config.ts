import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests against a running MunimAI (API + built SPA) seeded at stage month_end.
 *   E2E_BASE_URL  target (default http://127.0.0.1:8000; use the public Space URL for a live check)
 *   PW_CHANNEL    "chrome" or "msedge" to reuse an installed browser instead of downloading Chromium
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:8000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], channel: process.env.PW_CHANNEL || undefined },
    },
  ],
});
