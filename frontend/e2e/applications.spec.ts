import { expect, test, type Page, type Route } from "@playwright/test";

import type { Application, ApplicationStatus } from "../src/lib/types";
import { CV_ID, cv, draft, DRAFT_ID, job, JOB_ID, listItem, summary } from "./fixtures";
import { mockApi } from "./mock";

/**
 * Day 27: the Applications view and the review screen's application bar.
 * Every API call is answered here from an in-memory fake, so nothing is written.
 */

const APP_ID = "00000000-0000-4000-8000-00000000a001";
const APP_ID2 = "00000000-0000-4000-8000-00000000a002";
const JOB_ID2 = "00000000-0000-4000-8000-00000000f002";
const NEXT: Record<ApplicationStatus, ApplicationStatus[]> = {
  applied: ["interviewing", "offer", "rejected", "withdrawn"],
  interviewing: ["offer", "rejected", "withdrawn"],
  offer: ["rejected", "withdrawn"],
  rejected: [],
  withdrawn: [],
};

function application(patch: Partial<Application> = {}): Application {
  const at = "2026-01-02T10:00:00Z";
  const a: Application = {
    id: APP_ID,
    job_id: JOB_ID,
    title: "ZZ Fixture Backend Engineer",
    company: "ZZ Fixture Co",
    location: "Remote",
    source_url: "https://example.invalid/zz-fixture",
    status: "applied",
    applied_at: at,
    status_changed_at: at,
    channel: "Company site",
    applied_url: null,
    notes: "",
    follow_up_on: null,
    follow_up_due: false,
    revision: 1,
    updated_at: at,
    draft_id: DRAFT_ID,
    pdf_url: `/applications/${APP_ID}/pdf`,
    pdf_filename: "ZZ_Fixture.pdf",
    pdf_sha256: "0".repeat(64),
    next_statuses: NEXT.applied,
    can_undo: false,
    events: [{ id: `${APP_ID}-e1`, status: "applied", at, note: "" }],
    created_at: at,
    ...patch,
  };
  return { ...a, next_statuses: NEXT[a.status], can_undo: a.events.length > 1 };
}

/** A tiny stand-in for the applications API. */
function fakeApplications(apps: Application[]) {
  const calls: { key: string; body: unknown }[] = [];
  const body = (route: Route) => route.request().postDataJSON() as Record<string, unknown>;
  const save = (a: Application) => {
    const fixed = application(a);
    apps.splice(
      apps.findIndex((x) => x.id === a.id),
      1,
      fixed,
    );
    return { json: fixed };
  };
  const routes: Parameters<typeof mockApi>[1] = {
    "GET /cv/active": { json: cv },
    "GET /applications": (route) => {
      const sp = new URL(route.request().url()).searchParams;
      calls.push({ key: "GET /applications", body: sp.toString() });
      const statuses = sp.getAll("status");
      const due = sp.get("follow_up_due") === "true";
      const items = apps.filter((a) => (!statuses.length || statuses.includes(a.status)) && (!due || a.follow_up_due));
      const counts = {
        applied: 0,
        interviewing: 0,
        offer: 0,
        rejected: 0,
        withdrawn: 0,
        total: apps.length,
        follow_ups_due: 0,
      };
      apps.forEach((a) => {
        counts[a.status] += 1;
        if (a.follow_up_due) counts.follow_ups_due += 1;
      });
      return { json: { items, total: items.length, limit: 200, offset: 0, counts } };
    },
  };
  for (const id of [APP_ID, APP_ID2]) {
    const find = () => apps.find((a) => a.id === id)!;
    routes[`GET /applications/${id}`] = () => ({ json: find() });
    routes[`PATCH /applications/${id}`] = (route) => {
      const b = body(route);
      calls.push({ key: `PATCH ${id}`, body: b });
      return save({ ...find(), ...b });
    };
    routes[`POST /applications/${id}/status`] = (route) => {
      const b = body(route) as { status: ApplicationStatus };
      calls.push({ key: `POST ${id}/status`, body: b });
      const a = find();
      const at = "2026-01-05T10:00:00Z";
      return save({
        ...a,
        status: b.status,
        status_changed_at: at,
        events: [...a.events, { id: `${id}-e${a.events.length + 1}`, status: b.status, at, note: "" }],
      });
    };
    routes[`DELETE /applications/${id}/status/last`] = () => {
      calls.push({ key: `DELETE ${id}/status/last`, body: null });
      const a = find();
      const events = a.events.slice(0, -1);
      return save({ ...a, events, status: events.at(-1)!.status, status_changed_at: events.at(-1)!.at });
    };
  }
  return { routes, calls };
}

async function hydrated(page: Page, selector: string) {
  await page.waitForSelector(selector);
  await page.waitForTimeout(800);
}

// Never press keys in some other app that happens to hold the port.
test.afterEach(async ({ page }, info) => {
  if (info.status !== info.expectedStatus) return;
  await expect(page).toHaveTitle("Apta");
});

test("no applications yet", async ({ page }) => {
  const { routes } = fakeApplications([]);
  await mockApi(page, routes);
  await page.goto("/applications");
  await expect(page.getByText("No applications yet.")).toBeVisible();
});

test("chips with counts, keyboard status changes, undo, notes and follow-up", async ({ page }) => {
  const apps = [
    application(),
    application({
      id: APP_ID2,
      job_id: JOB_ID2,
      title: "ZZ Fixture Data Engineer",
      company: "ZZ Fixture Two",
      status: "interviewing",
      follow_up_on: "2026-01-03",
      follow_up_due: true,
      events: [
        { id: "e1", status: "applied", at: "2026-01-01T10:00:00Z", note: "" },
        { id: "e2", status: "interviewing", at: "2026-01-02T10:00:00Z", note: "Phone screen" },
      ],
    }),
  ];
  const { routes, calls } = fakeApplications(apps);
  await mockApi(page, routes);
  await page.goto("/applications");
  await hydrated(page, `tr[data-application-id="${APP_ID}"]`);

  await expect(page.getByRole("button", { name: /^applied 1/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /^interviewing 1/ })).toBeVisible();
  await expect(page.getByTestId("due-chip")).toContainText("1");

  // The first row is selected; its panel shows what was sent.
  const panel = page.getByTestId("application-detail");
  await expect(panel).toContainText("ZZ Fixture Backend Engineer");
  await expect(panel.getByTestId("application-pdf")).toHaveAttribute("href", /\/applications\/.*a001\/pdf$/);

  // i: interviewing, then z undoes it.
  await page.keyboard.press("i");
  await expect(page.getByText("ZZ Fixture Backend Engineer: interviewing. Press z to undo.")).toBeVisible();
  expect(calls.find((c) => c.key === `POST ${APP_ID}/status`)?.body).toMatchObject({ status: "interviewing" });
  await expect(panel.getByTestId("history")).toContainText("interviewing");
  await page.keyboard.press("z");
  await expect(page.getByText("ZZ Fixture Backend Engineer: back to applied.")).toBeVisible();
  await expect(page.locator(`tr[data-application-id="${APP_ID}"]`)).toContainText("applied");

  // n: notes, saved on leaving the field.
  await page.keyboard.press("n");
  await page.keyboard.type("ZZ recruiter call Friday");
  await page.keyboard.press("Escape");
  await expect(page.getByText("Notes saved.")).toBeVisible();
  expect(calls.find((c) => c.key === `PATCH ${APP_ID}`)?.body).toEqual({ notes: "ZZ recruiter call Friday" });

  // j: next row, which has a follow-up due.
  await page.keyboard.press("j");
  await expect(panel).toContainText("ZZ Fixture Data Engineer");
  await expect(panel.getByTestId("history")).toContainText("Phone screen");
  await expect(page.locator(`tr[data-application-id="${APP_ID2}"]`).getByTestId("follow-up")).toContainText(
    "2026-01-03",
  );

  // The due chip filters by follow_up_due and lives in the URL.
  await page.getByTestId("due-chip").click();
  await expect(page).toHaveURL(/due=1/);
  await expect(page.locator(`tr[data-application-id="${APP_ID}"]`)).toHaveCount(0);
  expect(calls.some((c) => c.key === "GET /applications" && String(c.body).includes("follow_up_due=true"))).toBe(true);

  // x: rejected. A closed application can't move again.
  await page.keyboard.press("x");
  await expect(page.getByText("ZZ Fixture Data Engineer: rejected. Press z to undo.")).toBeVisible();
  await page.keyboard.press("o");
  await expect(page.getByText("This application is rejected. Press z to undo that.")).toBeVisible();
});

test("review screen: record the application for an approved job", async ({ page }) => {
  const approved = draft({ status: "approved", approved_at: "2026-01-01T13:00:00Z" });
  let created: Application | null = null;
  let posted: unknown = null;
  await mockApi(page, {
    "GET /jobs": { json: { items: [listItem(job({ status: "approved" }))], total: 1, limit: 100, offset: 0 } },
    "GET /cv/active": { json: cv },
    [`GET /jobs/${JOB_ID}`]: { json: job({ status: "approved" }) },
    [`GET /jobs/${JOB_ID}/drafts`]: { json: [summary(approved)] },
    [`GET /drafts/${DRAFT_ID}`]: { json: approved },
    [`GET /cv/${CV_ID}`]: { json: cv },
    [`GET /drafts/${DRAFT_ID}/preview`]: { body: "<html><body><h1>Preview</h1></body></html>" },
    [`GET /jobs/${JOB_ID}/application`]: () =>
      created ? { json: created } : { status: 404, json: { detail: "no application" } },
    [`POST /jobs/${JOB_ID}/application`]: (route) => {
      posted = route.request().postDataJSON();
      created = application({ channel: "LinkedIn", follow_up_on: "2099-01-01" });
      return { status: 201, json: created };
    },
  });
  await page.goto(`/jobs/${JOB_ID}`);
  await hydrated(page, "[data-testid=application-bar]");
  await expect(page.getByTestId("application-bar")).toContainText("Not applied yet");

  await page.keyboard.press("a");
  const dialog = page.getByRole("dialog", { name: "Record application" });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel("Channel").fill("LinkedIn");
  await dialog.getByLabel("Follow up on").fill("2099-01-01");
  await dialog.getByRole("button", { name: /^Record/ }).click();

  await expect(page.getByText("Recorded: applied to ZZ Fixture Co.")).toBeVisible();
  expect(posted).toMatchObject({
    channel: "LinkedIn",
    applied_at: null, // today means now
    applied_url: "https://example.invalid/zz-fixture",
    follow_up_on: "2099-01-01",
  });
  const bar = page.getByTestId("application-bar");
  await expect(bar).toContainText("via LinkedIn");
  await expect(bar.getByRole("link", { name: /Open in Applications/ })).toHaveAttribute("href", /\/applications\?q=/);
});
