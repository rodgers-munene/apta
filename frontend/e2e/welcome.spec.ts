import { expect, test, type Page } from "@playwright/test";

import type { MasterCVCreate, MasterCVData, OnboardingAnswers } from "../src/lib/types";
import { detail, mockApi, type Reply } from "./mock";

/**
 * The first-run wizard: a new user with no CV and no search goes from the queue to /welcome,
 * uploads a CV (read by a mocked Groq), checks and saves it, answers a few questions and
 * starts the first search. Every call is mocked with "ZZ" data; nothing real is read or written.
 */

const CV_ID = "00000000-0000-4000-8000-00000000c201";

const read: MasterCVData = {
  basics: { name: "ZZ New Person", email: "zz.new@example.invalid", links: [] },
  skills: [{ category: "Languages", keywords: ["SQL", "Python"] }],
  experience: [
    {
      id: "zz-analytics",
      company: "ZZ Analytics",
      title: "Data Analyst",
      start: "2021-03",
      tech: ["SQL"],
      highlights: [{ id: "zz-analytics-h1", text: "ZZ built dashboards.", metrics: [], keywords: [] }],
    },
  ],
  projects: [],
  education: [],
  certifications: [],
  languages: [],
};

type Calls = { creates: MasterCVCreate[]; answers: OnboardingAnswers[]; runs: number };

async function newUserApi(page: Page): Promise<Calls> {
  const c: Calls = { creates: [], answers: [], runs: 0 };
  let saved = false;
  const routes: Record<string, Reply | ((r: never) => Reply)> = {
    "GET /jobs": { json: { items: [], total: 0, limit: 100, offset: 0 } },
    "GET /cv/active": () => (saved ? { json: { id: CV_ID, version: 1 } } : { status: 404, json: detail("No CV") }),
    "GET /settings/onboarding": () => ({
      json: {
        needed: !saved,
        cv_version: saved ? 1 : null,
        has_mailbox: false,
        suggested: saved
          ? { titles: ["Data Analyst"], levels: ["junior", "mid"], remote_only: false, onsite_locations: [] }
          : { titles: [], levels: [], remote_only: false, onsite_locations: [] },
      },
    }),
    "POST /cv/import": {
      json: { data: read, warnings: ["No phone found. ZZ note."], model: "zz-model", tokens: 150 },
    },
    "POST /cv": (route: { request(): { postDataJSON(): unknown } }) => {
      c.creates.push(route.request().postDataJSON() as MasterCVCreate);
      saved = true;
      return {
        status: 201,
        json: { id: CV_ID, label: "x", version: 1, is_active: true, created_at: "", updated_at: "", data: read },
      };
    },
    "POST /settings/onboarding": (route: { request(): { postDataJSON(): unknown } }) => {
      const body = route.request().postDataJSON() as OnboardingAnswers;
      c.answers.push(body);
      if (body.titles.some((t) => t.length < 2))
        return { status: 422, json: { detail: [{ loc: ["body", "titles", 0], msg: "Too short.", type: "x" }] } };
      return { json: { sources: ["remotive"], settings: { values: {}, fallback: {}, source: {}, updated_at: {} } } };
    },
    "POST /ingest/run": () => {
      c.runs += 1;
      return { status: 202, json: { sources: ["remotive"], run_ids: [] } };
    },
    "GET /ingest/runs": { json: [] },
    "GET /ingest/sources": { json: [] },
  };
  await mockApi(page, routes as Record<string, Reply>);
  return c;
}

// Never press keys in some other app that happens to hold the port.
test.afterEach(async ({ page }, info) => {
  if (info.status !== info.expectedStatus) return;
  await expect(page).toHaveTitle("Apta");
});

test.describe("welcome", () => {
  test("from an empty queue to the first search, without JSON", async ({ page }) => {
    const c = await newUserApi(page);
    await page.goto("/");
    await expect(page).toHaveURL(/\/welcome$/);
    await page.waitForTimeout(800); // hydrated

    // Step 1: the CV, read from a PDF and checked in the form.
    await page
      .getByLabel("Upload a CV as PDF or Word")
      .setInputFiles({ name: "zz-cv.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 zz") });
    await expect(page.getByTestId("cv-import-notes")).toContainText("No phone found");
    await expect(page.getByLabel("Version label")).toHaveValue("From zz-cv.pdf");
    await page.getByRole("button", { name: "Save as new version" }).click();
    expect(c.creates[0]).toMatchObject({ label: "From zz-cv.pdf", activate: true });
    expect(c.creates[0].data.basics.name).toBe("ZZ New Person");

    // Step 2: suggestions from the CV, a few answers, then the first run.
    const titles = page.getByLabel("Job titles");
    await expect(titles).toHaveValue("Data Analyst");
    await expect(page.getByRole("checkbox", { name: "Junior" })).toBeChecked();
    await expect(page.getByRole("checkbox", { name: "Mid" })).toBeChecked();

    await titles.fill("");
    await page.getByRole("button", { name: "Save and find jobs" }).click();
    await expect(page.getByText("Add at least one job title.")).toBeVisible();
    expect(c.answers).toHaveLength(0);

    await titles.fill("Data Analyst\nBI Analyst");
    await page.getByLabel(/Other cities or countries/).fill("ZZ City");
    await page.getByRole("button", { name: "Add a company" }).click();
    await page.getByLabel("Company 1 platform").selectOption("lever");
    await page.getByLabel("Company 1 name").fill("zz-co");
    await page.getByRole("button", { name: "Save and find jobs" }).click();

    await expect(page).toHaveURL(/\/ingest$/);
    expect(c.answers[0]).toEqual({
      titles: ["Data Analyst", "BI Analyst"],
      levels: ["junior", "mid"],
      remote_only: false,
      onsite_locations: ["ZZ City"],
      companies: { greenhouse: [], lever: [{ slug: "zz-co" }], ashby: [], workable: [] },
    });
    expect(c.runs).toBe(1);
  });

  test("skipping stops the redirect; the empty queue leads back", async ({ page }) => {
    const c = await newUserApi(page);
    await page.goto("/welcome");
    await page.waitForTimeout(800);
    await expect(page.getByText("Your CV", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Skip for now" }).click();
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByText("No jobs yet.")).toBeVisible();
    await page.waitForTimeout(800);
    await expect(page).toHaveURL(/\/$/);

    // The empty queue still leads back to the wizard.
    await page.getByRole("button", { name: "Set up your search" }).click();
    await expect(page).toHaveURL(/\/welcome$/);
    expect(c.creates).toHaveLength(0);
  });
});
