import { expect, test, type Page } from "@playwright/test";

import type { Application, JobStatus } from "../src/lib/types";
import { APP_ID, application, fakeApplications } from "./applicationsFixture";
import { CV_ID, cv, draft, DRAFT_ID, job, JOB_ID, listItem, summary } from "./fixtures";
import { mockApi, type Handler, type Reply } from "./mock";
import { initial, SECRETS } from "./settingsFixture";

/**
 * Day 33: the daily flow on a 375 px phone, by touch only. Every screen must fit the width
 * (nothing scrolls sideways except rows meant to) and every control must be at least 44 px.
 * All API calls are answered from an in-memory fake with "ZZ" data; nothing is written.
 */

test.use({ viewport: { width: 375, height: 812 }, isMobile: true, hasTouch: true });

const PDF = {
  url: `/drafts/${DRAFT_ID}/pdf`,
  filename: "ZZ_Fixture.pdf",
  pages: 1,
  density: "normal",
  page_size: "A4",
  warnings: [],
  rendered_at: "2026-01-01T13:00:00Z",
};

/** Controls smaller than 44 × 44 px. A checkbox counts by its label; links inside text are exempt. */
async function smallTargets(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const small: string[] = [];
    const sel = "button, a[href], select, input, textarea, summary, [role=tab]";
    for (const el of Array.from(document.querySelectorAll<HTMLElement>(sel))) {
      if (el.closest("p, li > span, [data-inline-links]") && el.tagName === "A") continue;
      if (el instanceof HTMLInputElement && el.type === "hidden") continue;
      let target: HTMLElement = el;
      if (el instanceof HTMLInputElement && ["checkbox", "radio", "file"].includes(el.type)) {
        if (el.type === "file") continue; // a file input sits behind its own button
        target = el.closest("label") ?? el;
      }
      const r = target.getBoundingClientRect();
      const style = getComputedStyle(target);
      if (r.width === 0 || r.height === 0 || style.visibility === "hidden") continue;
      if (r.height < 43.5 || r.width < 43.5) {
        const name =
          (el.getAttribute("aria-label") ?? el.textContent ?? el.tagName).trim().slice(0, 40) ||
          `${el.getAttribute("type") ?? ""} in ${el.closest("[data-field]")?.getAttribute("data-field") ?? "?"}`;
        small.push(`${el.tagName.toLowerCase()} "${name}" ${Math.round(r.width)}×${Math.round(r.height)}`);
      }
    }
    return small;
  });
}

/** Elements that make the page, or a box not meant to scroll sideways, wider than the screen. */
async function overflow(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = [];
    const doc = document.documentElement;
    if (doc.scrollWidth > window.innerWidth) out.push(`page ${doc.scrollWidth}px wide`);
    for (const el of Array.from(document.querySelectorAll<HTMLElement>("body *"))) {
      const ox = getComputedStyle(el).overflowX;
      if ((ox === "auto" || ox === "scroll") && el.scrollWidth > el.clientWidth + 1 && !el.closest("[data-scroll-x]")) {
        // Name the widest thing inside, which is what needs fixing.
        const right = el.getBoundingClientRect().right;
        const wide = Array.from(el.querySelectorAll<HTMLElement>("*")).filter(
          (c) => c.getBoundingClientRect().right > right + 1 && c.children.length === 0,
        )[0];
        const where = wide?.closest("[data-field], [data-testid]");
        const at = where ? ` in ${where.getAttribute("data-field") ?? where.getAttribute("data-testid")}` : "";
        const what = wide
          ? `${wide.tagName.toLowerCase()} "${(wide.textContent ?? "").trim().slice(0, 30)}"${at}`
          : "?";
        out.push(`${el.tagName.toLowerCase()}.${el.className.toString().slice(0, 40)} scrolls sideways: ${what}`);
      }
    }
    return out;
  });
}

async function fits(page: Page, what: string) {
  expect(await overflow(page), `${what}: too wide`).toEqual([]);
  expect(await smallTargets(page), `${what}: targets under 44 px`).toEqual([]);
}

async function hydrated(page: Page, selector: string) {
  await page.waitForSelector(selector);
  await page.waitForTimeout(800);
}

/** A queued job that gets tailored, approved and applied to, as the real API would answer. */
async function dailyApi(page: Page) {
  let status: JobStatus = "queued";
  let d = draft();
  let drafted = false;
  const apps: Application[] = [];
  const { routes: appRoutes, calls } = fakeApplications(apps);
  const j = () => job({ status, match_score: drafted ? 80 : null });
  const routes: Record<string, Reply | Handler> = {
    ...appRoutes,
    "GET /settings/onboarding": {
      json: {
        needed: false,
        cv_version: 1,
        has_mailbox: false,
        suggested: { titles: [], levels: [], remote_only: false, onsite_locations: [] },
      },
    },
    "GET /jobs": () => ({ json: { items: [listItem(j())], total: 1, limit: 100, offset: 0 } }),
    "GET /jobs/sources": { json: ["manual"] },
    "GET /cv/active": { json: cv },
    [`GET /cv/${CV_ID}`]: { json: cv },
    [`GET /jobs/${JOB_ID}`]: () => ({ json: j() }),
    [`POST /jobs/${JOB_ID}/tailor`]: () => {
      // The worker's result, at once.
      status = "in_review";
      drafted = true;
      return { status: 202, json: j() };
    },
    [`GET /jobs/${JOB_ID}/drafts`]: () => ({ json: drafted ? [summary(d)] : [] }),
    [`GET /drafts/${DRAFT_ID}`]: () => ({ json: d }),
    [`GET /drafts/${DRAFT_ID}/preview`]: { body: "<html><body><h1>ZZ preview</h1></body></html>" },
    [`POST /drafts/${DRAFT_ID}/approve`]: () => {
      status = "approved";
      d = draft({ status: "approved", approved_at: "2026-01-01T13:00:00Z", pdf: PDF });
      return { json: d };
    },
    [`GET /drafts/${DRAFT_ID}/pdf`]: { body: "%PDF-1.4 zz" },
    [`GET /applications/${APP_ID}/pdf`]: { body: "%PDF-1.4 zz" },
    [`GET /jobs/${JOB_ID}/application`]: () =>
      apps.length ? { json: apps[0] } : { status: 404, json: { detail: "no application" } },
    [`POST /jobs/${JOB_ID}/application`]: (route) => {
      const body = route.request().postDataJSON() as { channel: string };
      apps.push(application({ channel: body.channel }));
      return { status: 201, json: apps[0] };
    },
  };
  await mockApi(page, routes);
  return { calls };
}

// Never press keys in some other app that happens to hold the port.
test.afterEach(async ({ page }, info) => {
  if (info.status !== info.expectedStatus) return;
  await expect(page).toHaveTitle("Apta");
});

test("the daily flow on a phone: tailor, check, approve, share, record, follow up", async ({ page }) => {
  // The phone's share sheet, recorded instead of shown.
  await page.addInitScript(() => {
    const w = window as unknown as { shared: string[] };
    w.shared = [];
    Object.assign(navigator, {
      canShare: (d: { files?: File[] }) => !!d.files,
      share: async (d: { files: File[] }) => void w.shared.push(...d.files.map((f) => `${f.name} ${f.type}`)),
    });
  });
  const { calls } = await dailyApi(page);

  // Queue: cards, not a table, with a Tailor button on the card.
  await page.goto("/");
  await hydrated(page, "[data-testid=job-cards]");
  await expect(page.locator("table")).toHaveCount(0);
  await fits(page, "queue");
  const card = page.locator(`[data-job-id="${JOB_ID}"]`);
  await card.getByRole("button", { name: "Tailor" }).tap();
  await expect(page.getByText("Tailoring: ZZ Fixture Backend Engineer")).toBeVisible();
  await expect(card).toContainText("match 80");

  // Review: one pane at a time, switched by tabs; the job itself is a tab.
  await card.getByRole("button", { name: /^Open ZZ Fixture Backend Engineer/ }).tap();
  await expect(page).toHaveURL(new RegExp(`/jobs/${JOB_ID}$`), { timeout: 20_000 }); // first visit compiles the page
  await hydrated(page, "[role=tablist]");
  const tabs = page.getByRole("tablist");
  await expect(tabs.getByRole("tab")).toHaveText([/^Job/, /^Bullets/, /^Cover letter/, /^PDF/]);
  await expect(page.getByText("Built a FastAPI service on PostgreSQL.")).toBeVisible();
  await fits(page, "review, bullets");
  await tabs.getByRole("tab", { name: "Job" }).tap();
  await expect(page.getByText(/We need a backend engineer/)).toBeVisible();
  await expect(page.getByText("Built a FastAPI service on PostgreSQL.")).toBeHidden();
  await fits(page, "review, job");
  await tabs.getByRole("tab", { name: "Cover letter" }).tap();
  await expect(page.getByText("I'd like to apply.")).toBeVisible();

  // Approve, then open, share or download the PDF.
  await page.getByRole("button", { name: "Approve" }).tap();
  await expect(page.getByText("Approved. 1-page PDF ready to download.")).toBeVisible();
  await tabs.getByRole("tab", { name: "PDF" }).tap();
  const pdf = page.getByTestId("pdf-actions");
  await expect(pdf.getByRole("link", { name: "Open PDF" })).toHaveAttribute(
    "href",
    new RegExp(`/drafts/${DRAFT_ID}/pdf\\?inline=true$`),
  );
  await expect(pdf.getByTestId("pdf-download")).toHaveAttribute("download", "ZZ_Fixture.pdf");
  await pdf.getByRole("button", { name: "Share" }).tap();
  await expect
    .poll(() => page.evaluate(() => (window as unknown as { shared: string[] }).shared))
    .toEqual(["ZZ_Fixture.pdf application/pdf"]);
  await expect(page.locator("iframe")).toHaveCount(0); // phones can't show a PDF in a frame
  await fits(page, "review, pdf");

  // Record the application with a button, not the a key.
  await page.getByRole("button", { name: "Record application" }).tap();
  const dialog = page.getByRole("dialog", { name: "Record application" });
  await dialog.getByLabel("Channel").fill("ZZ LinkedIn");
  await fits(page, "record dialog");
  await dialog.getByRole("button", { name: /^Record/ }).tap();
  await expect(page.getByText("Recorded: applied to ZZ Fixture Co.")).toBeVisible();

  // Applications: cards, then a full-screen detail with buttons for every shortcut.
  await page.getByRole("link", { name: "Applications", exact: true }).tap();
  await hydrated(page, "[data-testid=application-cards]");
  await fits(page, "applications");
  await page.locator(`[data-application-id="${APP_ID}"]`).getByRole("button").first().tap();
  const detail = page.getByTestId("application-detail");
  await expect(detail).toContainText("ZZ Fixture Backend Engineer");
  await fits(page, "application detail");

  await detail.getByRole("button", { name: "interviewing", exact: true }).tap();
  await expect(detail.getByTestId("history")).toContainText("interviewing");
  expect(calls.find((c) => c.key === `POST ${APP_ID}/status`)?.body).toMatchObject({ status: "interviewing" });
  await detail.getByRole("button", { name: "Undo interviewing" }).tap();
  await expect(detail.getByRole("button", { name: "interviewing", exact: true })).toBeVisible();

  await detail.getByLabel("Notes").fill("ZZ call on Friday");
  await detail.getByLabel("Follow-up date").tap(); // leaving the notes saves them
  await expect(page.getByText("Notes saved.")).toBeVisible();
  expect(calls.find((c) => c.key === `PATCH ${APP_ID}`)?.body).toEqual({ notes: "ZZ call on Friday" });
  await detail.getByLabel("Follow-up date").fill("2099-01-01");
  await expect
    .poll(() => calls.filter((c) => c.key === `PATCH ${APP_ID}`).at(-1)?.body)
    .toEqual({
      follow_up_on: "2099-01-01",
    });

  await page.getByRole("button", { name: "← Applications" }).tap();
  await expect(page.getByTestId("application-cards")).toBeVisible();
});

test("the other screens fit a phone too", async ({ page }) => {
  const settings = initial();
  await mockApi(page, {
    "GET /settings/onboarding": {
      json: {
        needed: false,
        cv_version: 1,
        has_mailbox: false,
        suggested: { titles: [], levels: [], remote_only: false, onsite_locations: [] },
      },
    },
    // The queue is empty; Ingestion lists one job the pre-filter turned down.
    "GET /jobs": (route) => {
      const rejected = new URL(route.request().url()).searchParams.get("status") === "rejected";
      const items = rejected
        ? [listItem(job({ status: "rejected", prefilter_score: 20, rejected_because: ["ZZ title not wanted"] }))]
        : [];
      return { json: { items, total: items.length, limit: 100, offset: 0 } };
    },
    "GET /jobs/sources": { json: [] },
    "GET /cv/active": { json: cv },
    "GET /cv/versions": {
      json: [{ id: CV_ID, label: "ZZ", version: 1, is_active: true, created_at: cv.created_at, drafts: 0 }],
    },
    [`GET /cv/${CV_ID}`]: { json: cv },
    "GET /settings": { json: settings },
    "GET /settings/secrets": { json: SECRETS },
    "GET /ingest/runs": { json: [] },
    "GET /ingest/sources": {
      json: [{ name: "remotive", description: "ZZ fixture remote jobs.", scheduled: true }],
    },
  });

  await page.goto("/");
  await hydrated(page, "main");
  await expect(page.getByText("No jobs yet.")).toBeVisible();
  await fits(page, "empty queue");

  await page.getByRole("link", { name: "Settings", exact: true }).tap();
  await hydrated(page, "nav[aria-label='Settings sections']");
  for (const link of await page.getByRole("navigation", { name: "Settings sections" }).getByRole("link").all()) {
    const name = (await link.textContent())?.trim() ?? "";
    await link.tap();
    await page.waitForTimeout(300);
    await fits(page, `settings, ${name}`);
  }

  await page.getByRole("link", { name: "Ingestion", exact: true }).tap();
  await hydrated(page, "main");
  await expect(page.getByText("ZZ title not wanted")).toBeVisible();
  await fits(page, "ingestion");

  await page.goto("/welcome");
  await hydrated(page, "main");
  await fits(page, "welcome");
});
