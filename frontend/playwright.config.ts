import { defineConfig, devices } from "@playwright/test";

// Smoke test against a running stack (API on :8000, web on :3000); it doesn't start them.
//   pnpm e2e                                  # dev server or `next start`
//   E2E_BASE_URL=http://localhost:3000 pnpm e2e
// PLAYWRIGHT_CHROMIUM_PATH points at an existing Chromium instead of `playwright install chromium`.
export default defineConfig({
  testDir: "e2e",
  timeout: 180_000, // one real Groq call, plus a PDF render
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
    acceptDownloads: true,
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1400, height: 900 },
        launchOptions: process.env.PLAYWRIGHT_CHROMIUM_PATH
          ? { executablePath: process.env.PLAYWRIGHT_CHROMIUM_PATH }
          : {},
      },
    },
  ],
});
