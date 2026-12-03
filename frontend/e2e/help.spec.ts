import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { APP_ID } from "./applicationsFixture";
import { dailyApi } from "./dailyFixture";
import { JOB_ID } from "./fixtures";
import { detail, mockApi } from "./mock";
import { fits, PHONE } from "./phone";

/**
 * Day 34: the in-app manual. The page is a copy of docs/MANUAL.md, shows every screenshot,
 * fits a phone, and can be read before signing in.
 *
 * The screenshots come from the last test, with made-up "ZZ" data, at phone size:
 *   HELP_SHOTS=1 pnpm e2e help
 */

test.use(PHONE);

const SHOTS = "public/help";

test.afterEach(async ({ page }, info) => {
  if (info.status !== "passed" || page.url() === "about:blank") return;
  await expect(page).toHaveTitle("Apta");
});

test("the app's copy of the manual is up to date (run `pnpm manual` if not)", () => {
  const docs = readFileSync("../docs/MANUAL.md", "utf8");
  const copy = readFileSync("src/content/manual.md", "utf8");
  expect(copy).toBe(docs);
});

test("Help shows the manual with its screenshots, on a phone, signed in or not", async ({ page }) => {
  await mockApi(page, { "GET /auth/me": { status: 401, json: detail("Not signed in") } });
  await page.goto("/help");
  await page.waitForTimeout(800);
  await expect(page).toHaveURL(/\/help$/); // not sent to /signin
  const manual = page.getByTestId("manual");
  await expect(manual.getByRole("heading", { level: 1 })).toHaveText("Using Apta");
  for (const h of [
    "1. Getting in",
    "3. The daily flow",
    "4. What the scores mean",
    "7. Privacy: what Apta stores, and deleting it",
  ])
    await expect(manual.getByRole("heading", { name: h })).toBeVisible();

  // Every screenshot exists and loads.
  const images = manual.locator("img");
  expect(await images.count()).toBeGreaterThanOrEqual(6);
  for (const img of await images.all()) {
    await img.scrollIntoViewIfNeeded();
    await expect.poll(() => img.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0)).toBe(true);
  }

  // The contents link to their sections.
  await page
    .getByRole("navigation", { name: "Contents" })
    .getByRole("link", { name: "5. What to check before approving" })
    .tap();
  await expect(page).toHaveURL(/#5-what-to-check-before-approving$/);
  await fits(page, "help");

  // The sign-in page points here.
  await page.goto("/signin");
  await expect(page.getByRole("link", { name: "How to get in" })).toHaveAttribute("href", "/help#1-getting-in");
  await page.getByRole("link", { name: "Privacy" }).tap();
  await expect(page).toHaveURL(/\/help#7-privacy-what-apta-stores-and-deleting-it$/);
  await expect(page.getByRole("heading", { name: "7. Privacy: what Apta stores, and deleting it" })).toBeInViewport();
});

async function shot(page: Page, name: string) {
  await page.waitForTimeout(400); // toasts and transitions settle
  await page.evaluate(() => document.querySelectorAll("nextjs-portal").forEach((el) => el.remove())); // the dev badge
  await page.screenshot({ path: `${SHOTS}/${name}.png` });
}

test("screenshots for the manual", async ({ page }) => {
  test.skip(!process.env.HELP_SHOTS, "Set HELP_SHOTS=1 to retake the manual's screenshots.");
  test.setTimeout(120_000);
  await page.addInitScript(() => Object.assign(navigator, { canShare: () => true, share: async () => undefined }));

  await mockApi(page, { "GET /auth/me": { status: 401, json: detail("Not signed in") } });
  await page.goto("/signin");
  await page.waitForTimeout(800);
  await shot(page, "signin");
  await page.unrouteAll();

  await dailyApi(page);
  await page.goto("/");
  await page.waitForSelector("[data-testid=job-cards]");
  await page.waitForTimeout(800);
  await shot(page, "queue");

  await page.locator(`[data-job-id="${JOB_ID}"]`).getByRole("button", { name: "Tailor" }).tap();
  await page.waitForTimeout(3000); // the toast goes
  await page.locator(`[data-job-id="${JOB_ID}"]`).getByRole("button", { name: /^Open/ }).tap();
  await page.waitForSelector("[role=tablist]", { timeout: 20_000 });
  await page.waitForTimeout(800);
  await page.getByRole("button", { name: "Evidence" }).tap();
  await shot(page, "review");

  await page.getByRole("button", { name: "Approve" }).tap();
  await expect(page.getByText(/PDF ready/)).toBeVisible();
  await page.getByRole("tab", { name: "PDF" }).tap();
  await page.waitForTimeout(3000);
  await shot(page, "pdf");

  await page.getByRole("button", { name: "Record application" }).tap();
  const dialog = page.getByRole("dialog", { name: "Record application" });
  await dialog.getByLabel("Channel").fill("Company site");
  await shot(page, "record");
  await dialog.getByRole("button", { name: /^Record/ }).tap();
  await page.waitForTimeout(3000);

  await page.getByRole("link", { name: "Applications", exact: true }).tap();
  await page.waitForSelector("[data-testid=application-cards]");
  await page.locator(`[data-application-id="${APP_ID}"]`).getByRole("button").first().tap();
  await page.getByTestId("application-detail").getByLabel("Notes").fill("Spoke to the recruiter. Interview next week.");
  await page.getByTestId("application-detail").getByLabel("Follow-up date").fill("2026-12-09");
  await page.waitForTimeout(3000);
  await shot(page, "application");
});
