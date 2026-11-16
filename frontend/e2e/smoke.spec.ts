import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

/**
 * The main flow, keyboard first: add a job → tailor → edit → approve → download.
 *
 * Runs against the live stack and makes ONE real tailoring call (Groq). The job it
 * creates is a throwaway ("ZZ Smoke <stamp>", unique company and URL); it is deleted
 * afterwards with its drafts and PDF unless E2E_KEEP=1.
 *
 * The test only ever looks at a queue filtered to its own job, so a stray key can't
 * touch real jobs.
 */

const API = process.env.E2E_API_URL ?? "http://localhost:8000";
const stamp = `${Date.now()}`;
const TITLE = `ZZ Smoke ${stamp} Backend Engineer`;
const COMPANY = `ZZ Smoke Co ${stamp}`;
const SOURCE_URL = `https://example.invalid/zz-smoke/${stamp}`;
const MARKER = `smoke-edit-${stamp}`;
const REPO = path.resolve(__dirname, "../..");

const DESCRIPTION = `We are hiring a backend engineer to build and run our Python services.

Responsibilities:
- Design and maintain REST APIs with FastAPI and PostgreSQL.
- Write tests, review code and improve CI pipelines.
- Containerise services with Docker and deploy them to the cloud.
- Work with product and frontend engineers on new features.

Requirements:
- 3+ years of Python in production.
- Solid SQL and relational data modelling.
- Experience with Docker, Git and automated testing.
- Nice to have: TypeScript, React, message queues.`;

let jobId: string | undefined;

/** Pages must be hydrated before keys reach the hotkey handlers. */
async function hydrated(page: Page, selector: string) {
  await page.waitForSelector(selector);
  await page.waitForTimeout(800);
}

/** A focused button eats Enter/Esc; hotkeys should go to the page. */
const blur = (page: Page) => page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());

test.afterAll(() => {
  if (process.env.E2E_KEEP || !jobId || !/^[0-9a-f-]{36}$/.test(jobId)) return;
  // Literal id and stamp only (both validated); drafts cascade.
  const run = (args: string[]) => execFileSync("docker", ["compose", ...args], { cwd: REPO, stdio: "pipe" });
  run(["exec", "-T", "db", "psql", "-U", "apta", "-d", "apta", "-c",
    `DELETE FROM jobs WHERE id = '${jobId}' AND title LIKE 'ZZ Smoke %' AND company = '${COMPANY}'`]); // prettier-ignore
  run(["exec", "-T", "api", "rm", "-rf", `/app/storage/pdfs/${jobId}`]);
});

test("add → tailor → edit → approve → download", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));

  // 1. Queue filtered to this run's job only: empty to begin with.
  await page.goto(`/?q=${encodeURIComponent(`ZZ Smoke ${stamp}`)}`);
  await expect(page, "E2E_BASE_URL must point at Apta, not another app on that port").toHaveTitle("Apta");
  await hydrated(page, "text=No jobs match these filters.");

  // 2. n opens the dialog; Ctrl+Enter adds the job and starts tailoring.
  await page.keyboard.press("n");
  const dialog = page.getByRole("dialog", { name: "New job" });
  await dialog.getByLabel("Title").fill(TITLE);
  await dialog.getByLabel("Company").fill(COMPANY);
  await dialog.getByLabel("Location").fill("Remote");
  await dialog.getByLabel("Posting URL").fill(SOURCE_URL);
  await dialog.getByLabel("Description").fill(DESCRIPTION);
  await expect(dialog.getByLabel("Tailor right away")).toBeChecked();
  await dialog.getByLabel("Description").press("Control+Enter");
  await expect(dialog).toBeHidden();

  const row = page.locator("tr[data-job-id]");
  await expect(row).toHaveCount(1);
  jobId = (await row.getAttribute("data-job-id")) ?? undefined;
  expect(jobId).toMatch(/^[0-9a-f-]{36}$/);

  // 3. Tailoring runs in the background; the row polls to "in review".
  await expect(row).toContainText("in review", { timeout: 150_000 });

  // 4. Enter opens the review screen.
  await blur(page);
  await page.keyboard.press("Enter");
  await page.waitForURL(`**/jobs/${jobId}`);
  await hydrated(page, "[data-pane=draft] [role=toolbar]");

  // 5. i edits; the cursor starts in the summary. Append a marker, Esc, autosave.
  await page.keyboard.press("i");
  const summary = page.locator("[data-editor] textarea").first();
  await expect(summary).toBeFocused();
  await summary.press("Control+End");
  await page.keyboard.type(` ${MARKER}`);
  await page.keyboard.press("Escape"); // leave the field
  await expect(page.getByTestId("save-state")).toHaveText("Saved", { timeout: 15_000 });
  const drafts = await (await page.request.get(`${API}/jobs/${jobId}/drafts`)).json();
  const draft = await (await page.request.get(`${API}/drafts/${drafts[0].id}`)).json();
  expect(draft.content.summary).toContain(MARKER);

  // 6. Ctrl+Enter approves (through the fact-warning prompt if there is one).
  await blur(page);
  await page.keyboard.press("Control+Enter");
  const anyway = page.getByRole("button", { name: "Approve anyway" });
  const approved = page.getByText("Approved PDF");
  await expect(anyway.or(approved)).toBeVisible({ timeout: 60_000 });
  if (await anyway.isVisible()) await anyway.click();
  await expect(approved).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("approve-error")).toHaveCount(0);

  // 7. d downloads the PDF.
  await blur(page);
  const [download] = await Promise.all([page.waitForEvent("download"), page.keyboard.press("d")]);
  expect(download.suggestedFilename()).toMatch(/\.pdf$/);
  const bytes = readFileSync(await download.path());
  expect(bytes.subarray(0, 4).toString()).toBe("%PDF");

  // 8. Back in the (still filtered) queue, the job shows as approved.
  await page.keyboard.press("u");
  await expect(page.locator(`tr[data-job-id="${jobId}"]`)).toContainText("approved");

  expect(errors).toEqual([]);
});
