import { expect, test, type Page, type Route } from "@playwright/test";

import { API, CV_ID, cv, draft, DRAFT_ID, job, JOB_ID, listItem, summary } from "./fixtures";

/**
 * Empty, loading and error states of the queue and review screens.
 *
 * Every API request is answered here (page.route), so these tests need no backend
 * data, make no LLM calls and write nothing. Only the web app has to be running.
 */

type Reply = { status?: number; json?: unknown; body?: string; abort?: boolean; delayMs?: number };
type Handler = (route: Route) => Reply | undefined;

const detail = (msg: string) => ({ detail: msg });

/** Answer API calls from `routes` ("GET /jobs/{id}" → reply); anything else 404s. */
async function mockApi(page: Page, routes: Record<string, Reply | Handler>) {
  const origin = new URL(API).origin;
  await page.route(
    (url) => url.origin === origin,
    async (route) => {
      const req = route.request();
      const key = `${req.method()} ${new URL(req.url()).pathname}`;
      const r = routes[key];
      const reply: Reply = (typeof r === "function" ? r(route) : r) ?? {
        status: 404,
        json: detail(`${key} not mocked`),
      };
      if (reply.delayMs) await new Promise((res) => setTimeout(res, reply.delayMs));
      if (reply.abort) return route.abort("connectionrefused");
      await route.fulfill({
        status: reply.status ?? 200,
        contentType: reply.body !== undefined ? "text/html" : "application/json",
        headers: { "access-control-allow-origin": "*" },
        body: reply.body ?? JSON.stringify(reply.json ?? null),
      });
    },
  );
}

const page1 = (items: unknown[]) => ({ json: { items, total: items.length, limit: 100, offset: 0 } });
const activeCv = { json: cv };

async function hydrated(page: Page, selector: string) {
  await page.waitForSelector(selector);
  await page.waitForTimeout(800);
}

// Never press keys in some other app that happens to hold the port.
test.afterEach(async ({ page }, info) => {
  if (info.status !== info.expectedStatus) return;
  await expect(page).toHaveTitle("Apta");
});

// --- queue --------------------------------------------------------------------------

test.describe("queue", () => {
  test("loading, then the empty queue", async ({ page }) => {
    await mockApi(page, { "GET /jobs": { ...page1([]), delayMs: 1500 }, "GET /cv/active": activeCv });
    await page.goto("/");
    await expect(page.getByText("Loading jobs…")).toBeVisible();
    await expect(page.getByText("No jobs yet.")).toBeVisible();
    await page
      .getByRole("button", { name: /New job/ })
      .last()
      .click();
    await expect(page.getByRole("dialog", { name: "New job" })).toBeVisible();
  });

  test("no matches for the filters, and clearing them", async ({ page }) => {
    await mockApi(page, {
      "GET /jobs": (route) =>
        new URL(route.request().url()).searchParams.get("q") ? page1([]) : page1([listItem(job())]),
      "GET /cv/active": activeCv,
    });
    await page.goto("/?q=ZZ+nothing");
    await expect(page.getByText("No jobs match these filters.")).toBeVisible();
    await page.getByRole("button", { name: "Clear filters" }).click();
    await expect(page.locator(`tr[data-job-id="${JOB_ID}"]`)).toBeVisible();
    await expect(page).toHaveURL(/\/$/);
  });

  test("API down, then retry", async ({ page }) => {
    let down = true;
    await mockApi(page, {
      "GET /jobs": () => (down ? { abort: true } : page1([listItem(job())])),
      "GET /cv/active": () => (down ? { abort: true } : activeCv),
    });
    await page.goto("/?q=ZZ+Fixture");
    await expect(page.getByText("The API isn't responding.")).toBeVisible();
    await expect(page.getByText(/Can't reach the API at .*docker compose up/)).toBeVisible();
    // No CV warning while the API is down: unknown isn't "missing".
    await expect(page.getByTestId("no-cv")).toHaveCount(0);
    down = false;
    await page.getByRole("button", { name: /Retry/ }).click();
    await expect(page.locator(`tr[data-job-id="${JOB_ID}"]`)).toBeVisible();
  });

  test("no active CV", async ({ page }) => {
    await mockApi(page, {
      "GET /jobs": page1([listItem(job({ status: "queued" }))]),
      "GET /cv/active": { status: 404, json: detail("No active CV.") },
    });
    await page.goto("/?q=ZZ+Fixture");
    await expect(page.getByTestId("no-cv")).toContainText("No active master CV");
  });

  test("adding a job whose URL is already saved keeps the form open", async ({ page }) => {
    const existing = job({ title: "ZZ Fixture Existing", status: "approved" });
    await mockApi(page, {
      "GET /jobs": page1([listItem(existing)]),
      "GET /cv/active": activeCv,
      "POST /jobs": { status: 200, json: existing }, // 200, not 201: the URL is already known
    });
    await page.goto("/?q=ZZ+Fixture");
    await hydrated(page, "text=ZZ Fixture Existing");
    await page
      .getByRole("button", { name: /new job/i })
      .first()
      .click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Title", { exact: true }).fill("ZZ Fixture Other Role");
    await dialog.getByLabel("Company").fill("ZZ Co");
    await dialog.getByLabel("Posting URL").fill("https://example.com/same-link");
    await dialog.getByLabel("Description").fill("Pasted description that must survive.");
    await dialog.getByRole("button", { name: /add job/i }).click();

    await expect(page.getByTestId("duplicate-url")).toContainText("ZZ Fixture Existing");
    await expect(dialog.getByLabel("Description")).toHaveValue("Pasted description that must survive.");
  });
});

// --- review -------------------------------------------------------------------------

/** A job in review with one draft; `over` replaces individual routes. */
function reviewRoutes(over: Record<string, Reply | Handler> = {}) {
  const d = draft();
  return {
    "GET /jobs": page1([listItem(job())]),
    "GET /cv/active": activeCv,
    [`GET /jobs/${JOB_ID}`]: { json: job() },
    [`GET /jobs/${JOB_ID}/drafts`]: { json: [summary(d)] },
    [`GET /drafts/${DRAFT_ID}`]: { json: d },
    [`GET /cv/${CV_ID}`]: activeCv,
    [`GET /drafts/${DRAFT_ID}/preview`]: { body: "<html><head></head><body><h1>Preview</h1></body></html>" },
    ...over,
  };
}

test.describe("review", () => {
  test("a job that doesn't exist", async ({ page }) => {
    await mockApi(page, reviewRoutes());
    await page.goto("/jobs/00000000-0000-4000-8000-000000000404");
    await expect(page.getByText("Job not found.")).toBeVisible();
    await page.waitForTimeout(800);
    await page.keyboard.press("Escape");
    await expect(page).toHaveURL(/\/(\?.*)?$/);
  });

  test("a malformed job id", async ({ page }) => {
    await mockApi(page, {
      ...reviewRoutes(),
      "GET /jobs/not-a-uuid": { status: 422, json: { detail: [{ loc: ["path", "job_id"], msg: "bad uuid" }] } },
    });
    await page.goto("/jobs/not-a-uuid");
    await expect(page.getByText("Job not found.")).toBeVisible();
  });

  test("API down", async ({ page }) => {
    await mockApi(page, reviewRoutes({ [`GET /jobs/${JOB_ID}`]: { abort: true } }));
    await page.goto(`/jobs/${JOB_ID}`);
    await expect(page.getByText("The API isn't responding.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Retry" })).toBeVisible();
  });

  test("loading, then a job that isn't tailored yet", async ({ page }) => {
    await mockApi(
      page,
      reviewRoutes({
        [`GET /jobs/${JOB_ID}`]: {
          json: job({ status: "queued", match_score: null, revision_count: 0 }),
          delayMs: 1200,
        },
        [`GET /jobs/${JOB_ID}/drafts`]: { json: [] },
      }),
    );
    await page.goto(`/jobs/${JOB_ID}`);
    await expect(page.getByText("Loading job…")).toBeVisible();
    await expect(page.getByText("Not tailored yet. Press t to tailor it.")).toBeVisible();
  });

  test("the draft fails to load", async ({ page }) => {
    await mockApi(page, reviewRoutes({ [`GET /drafts/${DRAFT_ID}`]: { status: 500, json: detail("boom") } }));
    await page.goto(`/jobs/${JOB_ID}`);
    await expect(page.getByText("Couldn't load the draft.")).toBeVisible({ timeout: 15_000 });
  });

  test("the CV the draft cites is missing", async ({ page }) => {
    await mockApi(
      page,
      reviewRoutes({ [`GET /cv/${CV_ID}`]: { status: 404, json: detail(`CV version ${CV_ID} not found`) } }),
    );
    await page.goto(`/jobs/${JOB_ID}`);
    await expect(page.getByText(/Couldn't load the CV version this draft was made from/)).toBeVisible();
    await expect(page.getByText("Built a FastAPI service on PostgreSQL.")).toBeVisible(); // the draft still shows
  });

  test("the preview fails to render", async ({ page }) => {
    await mockApi(
      page,
      reviewRoutes({
        [`GET /drafts/${DRAFT_ID}/preview`]: { status: 422, json: detail("Draft can't be rendered: bad ref") },
      }),
    );
    await page.goto(`/jobs/${JOB_ID}`);
    await hydrated(page, "[data-pane=draft] [role=toolbar]");
    await page.keyboard.press("3");
    await expect(page.getByText("Couldn't render the preview.")).toBeVisible();
    await expect(page.getByText("Draft can't be rendered: bad ref")).toBeVisible();
  });

  test("approve fails to render the PDF", async ({ page }) => {
    let approveCalls = 0;
    await mockApi(
      page,
      reviewRoutes({
        [`POST /drafts/${DRAFT_ID}/approve`]: () => {
          approveCalls++;
          return { status: 422, json: detail("Draft can't be rendered: font missing") };
        },
      }),
    );
    await page.goto(`/jobs/${JOB_ID}`);
    await hydrated(page, "[data-pane=draft] [role=toolbar]");
    await page.keyboard.press("Control+Enter");
    const banner = page.getByTestId("approve-error");
    await expect(banner).toContainText("Approve failed: Draft can't be rendered: font missing");
    await expect(banner).toContainText("Nothing was locked");
    expect(approveCalls).toBe(1);
    // Still editable: the Approve button is there to try again.
    await expect(page.getByRole("button", { name: /^Approve/ })).toBeEnabled();
    await banner.getByRole("button", { name: "Dismiss" }).click();
    await expect(banner).toHaveCount(0);
  });

  test("the approved PDF can't be fetched", async ({ page }) => {
    const approved = draft({
      status: "approved",
      approved_at: "2026-01-01T13:00:00Z",
      pdf: {
        url: `/drafts/${DRAFT_ID}/pdf`,
        filename: "Test_Person_ZZ_Fixture.pdf",
        pages: 1,
        density: "normal",
        page_size: "A4",
        warnings: [],
        rendered_at: "2026-01-01T13:00:00Z",
      },
    });
    await mockApi(
      page,
      reviewRoutes({
        [`GET /jobs/${JOB_ID}`]: { json: job({ status: "approved" }) },
        [`GET /jobs/${JOB_ID}/drafts`]: { json: [summary(approved)] },
        [`GET /drafts/${DRAFT_ID}`]: { json: approved },
        [`GET /drafts/${DRAFT_ID}/pdf`]: { status: 500, json: detail("Internal Server Error") },
      }),
    );
    await page.goto(`/jobs/${JOB_ID}`);
    await hydrated(page, "[data-pane=draft] [role=toolbar]");
    await page.keyboard.press("3");
    await expect(page.getByText("Couldn't render the PDF.")).toBeVisible();
  });
});

// --- Week 4: sources, pre-filter score and the ingestion panel -----------------------

const ingested = job({
  status: "queued",
  source: "remotive",
  remote_scope: "worldwide",
  match_score: null,
  revision_count: 0,
  prefilter_score: 72,
  posted_at: "2026-11-12T09:00:00Z",
  prefilter_why: ["skills: 4 of 5 terms on your CV", "title matches 'Backend Engineer'"],
  rejected_because: [],
});

test.describe("week 4", () => {
  test("queue: pre-filter score with reasons, source column and filters", async ({ page }) => {
    const seen: URLSearchParams[] = [];
    await mockApi(page, {
      "GET /jobs": (route) => {
        seen.push(new URL(route.request().url()).searchParams);
        return page1([listItem(ingested)]);
      },
      "GET /jobs/sources": { json: [{ source: "remotive", count: 1 }] },
      "GET /cv/active": activeCv,
    });
    await page.goto("/?status=queued");
    const row = page.locator(`tr[data-job-id="${JOB_ID}"]`);
    await expect(row.getByText("Remotive")).toBeVisible();
    const pre = row.getByTestId("prefilter-score");
    await expect(pre).toHaveText("72");
    await expect(pre).toHaveAttribute("title", /title matches 'Backend Engineer'/);
    await expect(row.getByTestId("posted")).toHaveAttribute("title", /^Posted .* ago\)$/);
    await expect(row.getByTestId("job-link")).toHaveAttribute("href", "https://example.invalid/zz-fixture");

    await page.getByLabel("Source").selectOption("remotive");
    await expect(page).toHaveURL(/source=remotive/);
    await page.getByRole("button", { name: "new since yesterday" }).click();
    await expect(page).toHaveURL(/new=1/);
    await expect.poll(() => seen.at(-1)?.get("new_within_hours")).toBe("24");
    expect(seen.at(-1)?.get("source")).toBe("remotive");
  });

  test("review header: source, remote scope and the original posting", async ({ page }) => {
    await mockApi(
      page,
      reviewRoutes({ [`GET /jobs/${JOB_ID}`]: { json: ingested }, [`GET /jobs/${JOB_ID}/drafts`]: { json: [] } }),
    );
    await page.goto(`/jobs/${JOB_ID}`);
    const origin = page.getByTestId("job-origin");
    await expect(origin.getByText("Remotive")).toBeVisible();
    await expect(origin.getByText("Remote, worldwide")).toBeVisible();
    await expect(origin.getByText("Pre-filter 72")).toBeVisible();
    await expect(origin.getByRole("link", { name: /Original posting/ })).toHaveAttribute(
      "href",
      "https://example.invalid/zz-fixture",
    );
  });

  test("ingestion panel: last runs, ingest now, and restoring a filtered job", async ({ page }) => {
    const rejected = job({
      ...ingested,
      status: "rejected",
      prefilter_score: 41,
      rejected_because: ["score 41 is below the threshold 55"],
    });
    let posted: unknown = "none";
    let patched: unknown = null;
    const run = {
      id: "00000000-0000-4000-8000-00000000a001",
      source: "remotive",
      trigger: "schedule",
      started_at: "2026-01-01T05:00:00Z",
      finished_at: "2026-01-01T05:00:09Z",
      fetched: 20,
      new: 5,
      rejected: 3,
      duplicate: 10,
      filtered: 2,
      errors: 1,
      error: "ZZ fixture: one posting failed",
      ok: true,
    };
    await mockApi(page, {
      "GET /ingest/sources": {
        json: [
          { name: "remotive", description: "Remotive", scheduled: true },
          { name: "jobindex", description: "JobIndex", scheduled: false },
        ],
      },
      "GET /ingest/runs": { json: [run] },
      "POST /ingest/run": (route) => {
        posted = route.request().postDataJSON();
        return { status: 202, json: { sources: ["remotive"], run_ids: [run.id] } };
      },
      "GET /jobs": page1([listItem(rejected)]),
      [`PATCH /jobs/${JOB_ID}`]: (route) => {
        patched = route.request().postDataJSON();
        return { json: { ...rejected, status: "queued" } };
      },
    });
    await page.goto("/ingest");
    const remotive = page.locator('tr[data-source="remotive"]');
    await expect(remotive.getByText("ZZ fixture: one posting failed")).toBeVisible();
    await expect(remotive.locator("td").nth(2)).toHaveText("20");
    await expect(page.locator('tr[data-source="jobindex"]').getByText("never")).toBeVisible();

    await page.getByRole("button", { name: "Ingest now" }).click();
    await expect.poll(() => posted).toBe(null);

    const filtered = page.locator(`tr[data-job-id="${JOB_ID}"]`);
    await expect(filtered.getByText("score 41 is below the threshold 55")).toBeVisible();
    await filtered.getByRole("button", { name: "Restore" }).click();
    await expect.poll(() => patched).toEqual({ status: "queued" });
  });
});

test("an unknown page", async ({ page }) => {
  await mockApi(page, {});
  await page.goto("/no-such-page");
  await expect(page.getByText("Page not found.")).toBeVisible();
});
