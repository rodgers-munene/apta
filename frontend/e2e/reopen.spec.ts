import { expect, test, type Page } from "@playwright/test";

import { CV_ID, cv, draft, DRAFT_ID, job, JOB_ID, listItem, summary } from "./fixtures";
import { APP_ID, application } from "./applicationsFixture";
import { mockApi } from "./mock";

/**
 * Changing things after tailoring: reopening an approved draft, editing the job,
 * adding a CV role the model left out, and the keywords it added from the CV.
 * Every API request is mocked; nothing is written.
 */

const DRAFT2_ID = "00000000-0000-4000-8000-00000000d002";
const page1 = (items: unknown[]) => ({ json: { items, total: items.length, limit: 100, offset: 0 } });

const pdf = {
  url: `/drafts/${DRAFT_ID}/pdf`,
  filename: "Test_Person_ZZ_Fixture.pdf",
  pages: 1,
  density: "normal" as const,
  page_size: "A4" as const,
  warnings: [],
  rendered_at: "2026-01-01T13:00:00Z",
};

/** The fixture CV plus an older role the draft leaves out. */
const cv2 = {
  ...cv,
  data: {
    ...cv.data,
    experience: [
      ...cv.data.experience,
      {
        id: "exp-0",
        company: "Older Ltd",
        title: "Junior Developer",
        start: "2017-01",
        end: "2019-12",
        tech: ["SQL"],
        highlights: [{ id: "exp-0-h1", text: "Wrote SQL reports for finance.", metrics: [], keywords: ["SQL"] }],
      },
    ],
  },
};

async function hydrated(page: Page, selector: string) {
  await page.waitForSelector(selector);
  await page.waitForTimeout(800);
}

test.afterEach(async ({ page }, info) => {
  if (info.status !== info.expectedStatus) return;
  await expect(page).toHaveTitle("Apta");
});

test("reopen an approved draft, then the job can be edited too", async ({ page }) => {
  let state: "approved" | "reopened" = "approved";
  const approved = draft({ status: "approved", approved_at: "2026-01-01T13:00:00Z", pdf });
  const r2 = draft({ id: DRAFT2_ID, revision: 2, generation_meta: { reopened_from: 1 } });
  const superseded = { ...approved, status: "superseded" as const, pdf: null };
  let reopenCalls = 0;

  await mockApi(page, {
    "GET /jobs": page1([listItem(job())]),
    "GET /cv/active": { json: cv },
    [`GET /cv/${CV_ID}`]: { json: cv },
    [`GET /jobs/${JOB_ID}`]: () => ({ json: job({ status: state === "approved" ? "approved" : "in_review" }) }),
    [`GET /jobs/${JOB_ID}/drafts`]: () => ({
      json: state === "approved" ? [summary(approved)] : [summary(r2), summary(superseded)],
    }),
    [`GET /drafts/${DRAFT_ID}`]: () => ({ json: state === "approved" ? approved : superseded }),
    [`GET /drafts/${DRAFT2_ID}`]: { json: r2 },
    [`POST /drafts/${DRAFT_ID}/reopen`]: () => {
      reopenCalls++;
      state = "reopened";
      return { status: 201, json: r2 };
    },
  });
  await page.goto(`/jobs/${JOB_ID}`);
  await hydrated(page, "[data-pane=draft] [role=toolbar]");

  // While approved, the job's details are locked and say how to unlock them.
  await page.getByTestId("edit-job").click();
  await expect(page.getByText("Reopen the approved draft to edit the job.")).toBeVisible();

  await page.getByRole("button", { name: "Reopen to edit" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("A recorded application keeps the PDF that was sent until you choose the new one.");
  await dialog.getByRole("button", { name: "Reopen", exact: true }).click();

  await expect(page.getByText("r2 is open for editing.")).toBeVisible();
  expect(reopenCalls).toBe(1);
  await expect(page).toHaveURL(new RegExp(`/jobs/${JOB_ID}$`)); // the newest revision, no ?rev
  await expect(page.getByRole("button", { name: /^Approve/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Reopen to edit" })).toHaveCount(0);
  await page.getByTestId("edit-job").click();
  await expect(page.getByTestId("job-form")).toBeVisible();
});

test("after approving r2, the application can take r2's PDF", async ({ page }) => {
  const r2 = draft({ id: DRAFT2_ID, revision: 2, status: "approved", approved_at: "2026-01-02T09:00:00Z", pdf });
  const r1 = { ...draft({ status: "superseded" }), pdf: null };
  let app = application({ revision: 1, draft_id: DRAFT_ID, channel: "Email" });
  let repins = 0;
  await mockApi(page, {
    "GET /jobs": page1([listItem(job({ status: "approved" }))]),
    "GET /cv/active": { json: cv },
    [`GET /cv/${CV_ID}`]: { json: cv },
    [`GET /jobs/${JOB_ID}`]: { json: job({ status: "approved" }) },
    [`GET /jobs/${JOB_ID}/drafts`]: { json: [summary(r2), summary(r1)] },
    [`GET /drafts/${DRAFT2_ID}`]: { json: r2 },
    [`GET /drafts/${DRAFT_ID}`]: { json: r1 },
    [`GET /jobs/${JOB_ID}/application`]: () => ({ json: app }),
    [`POST /applications/${APP_ID}/repin`]: () => {
      repins++;
      app = { ...app, revision: 2, draft_id: DRAFT2_ID };
      return { json: app };
    },
  });
  await page.goto(`/jobs/${JOB_ID}`);
  await hydrated(page, "[data-pane=draft] [role=toolbar]");

  const bar = page.getByTestId("application-bar");
  await expect(bar).toContainText("sent r1");
  await bar.getByTestId("repin").click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("The application has r1's PDF.");
  await dialog.getByRole("button", { name: "Use r2" }).click();

  await expect(page.getByText("The application now has r2's PDF.")).toBeVisible();
  expect(repins).toBe(1);
  await expect(bar).toContainText("sent r2");
  await expect(bar.getByTestId("repin")).toHaveCount(0);
});

test("edit the job, then the draft says it was tailored to the old version", async ({ page }) => {
  let edited = false;
  let body: Record<string, unknown> | null = null;
  const d = () => draft({ job_changed: edited });
  await mockApi(page, {
    "GET /jobs": page1([listItem(job())]),
    "GET /cv/active": { json: cv },
    [`GET /cv/${CV_ID}`]: { json: cv },
    [`GET /jobs/${JOB_ID}`]: () => ({
      json: job(edited ? { description: "Python, FastAPI, PostgreSQL. On call one week in six." } : {}),
    }),
    [`GET /jobs/${JOB_ID}/drafts`]: () => ({ json: [summary(d())] }),
    [`GET /drafts/${DRAFT_ID}`]: () => ({ json: d() }),
    [`PATCH /jobs/${JOB_ID}`]: (route) => {
      body = route.request().postDataJSON();
      edited = true;
      return { json: job({ description: String(body?.description) }) };
    },
  });
  await page.goto(`/jobs/${JOB_ID}`);
  await hydrated(page, "[data-pane=draft] [role=toolbar]");
  await expect(page.getByTestId("job-changed")).toHaveCount(0);

  await page.getByTestId("edit-job").click();
  const form = page.getByTestId("job-form");
  await form.getByLabel("Description").fill("Python, FastAPI, PostgreSQL. On call one week in six.");
  await form.getByRole("button", { name: "Save job" }).click();

  await expect(page.getByText("Job saved. Regenerate to tailor the draft to the changes.")).toBeVisible();
  expect(body).toMatchObject({
    title: "ZZ Fixture Backend Engineer",
    company: "ZZ Fixture Co",
    location: "Remote",
    description: "Python, FastAPI, PostgreSQL. On call one week in six.",
  });
  await expect(page.getByTestId("job-description")).toContainText("On call one week in six.");
  await expect(page.getByTestId("job-changed")).toContainText("The job was edited after r1 was tailored.");
});

test("added keywords show with their evidence; a left-out role can be added back", async ({ page }) => {
  const base = draft();
  const d = draft({
    content: {
      ...base.content,
      added_keywords: [{ keyword: "REST APIs", source_ids: ["exp-1-h1"], reason: "Built a FastAPI service." }],
      matched_keywords: [...base.content.matched_keywords, "REST APIs"],
    },
  });
  let saved: Record<string, unknown> | null = null;
  await mockApi(page, {
    "GET /jobs": page1([listItem(job())]),
    "GET /cv/active": { json: cv2 },
    [`GET /cv/${CV_ID}`]: { json: cv2 },
    [`GET /jobs/${JOB_ID}`]: { json: job() },
    [`GET /jobs/${JOB_ID}/drafts`]: { json: [summary(d)] },
    [`GET /drafts/${DRAFT_ID}`]: { json: d },
    [`PATCH /drafts/${DRAFT_ID}/content`]: (route) => {
      saved = route.request().postDataJSON();
      return { json: { ...d, content: saved, edited: true } };
    },
  });
  await page.goto(`/jobs/${JOB_ID}`);
  await hydrated(page, "[data-pane=draft] [role=toolbar]");

  const chip = page.getByTestId("added-keywords").getByText("REST APIs");
  await expect(chip).toHaveAttribute("title", "Built a FastAPI service. (cites exp-1-h1)");

  await page.keyboard.press("i");
  const add = page.getByTestId("add-role");
  await expect(add).toContainText("1 left out");
  await add.selectOption("exp-0");
  await expect(page.locator("[data-section='experience/exp-0'] textarea")).toHaveValue("Wrote SQL reports for finance.");
  await expect(add).toHaveCount(0);

  await page.keyboard.press("Escape"); // leave the field
  await page.keyboard.press("Escape"); // done: saves
  await expect.poll(() => saved).not.toBeNull();
  const content = saved as unknown as {
    experience: { ref_id: string; bullets: { source_ids: string[] }[] }[];
    added_keywords: unknown[];
  };
  // In the CV's order (the newer role first), citing the highlight it came from.
  expect(content.experience.map((s) => s.ref_id)).toEqual(["exp-1", "exp-0"]);
  expect(content.experience[1].bullets[0].source_ids).toEqual(["exp-0-h1"]);
  expect(content.added_keywords).toHaveLength(1);
});
