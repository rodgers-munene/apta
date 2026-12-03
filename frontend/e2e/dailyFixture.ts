import type { Page } from "@playwright/test";

import type { Application, JobStatus, TailoredDraft } from "../src/lib/types";
import { APP_ID, application, fakeApplications } from "./applicationsFixture";
import { CV_ID, cv, draft, DRAFT_ID, job, JOB_ID, listItem, summary } from "./fixtures";
import { mockApi, type Handler, type Reply } from "./mock";

/** The answer to GET /settings/onboarding for someone already set up. */
export const ONBOARDED = {
  json: {
    needed: false,
    cv_version: 1,
    has_mailbox: false,
    suggested: { titles: [], levels: [], remote_only: false, onsite_locations: [] },
  },
};

export const PDF = {
  url: `/drafts/${DRAFT_ID}/pdf`,
  filename: "ZZ_Fixture.pdf",
  pages: 1,
  density: "normal",
  page_size: "A4",
  warnings: [],
  rendered_at: "2026-01-01T13:00:00Z",
};

/** A queued job that gets tailored, approved and applied to, as the real API would answer. */
export async function dailyApi(page: Page, opts: { draft?: Partial<TailoredDraft> } = {}) {
  let status: JobStatus = "queued";
  let d = draft(opts.draft);
  let drafted = false;
  const apps: Application[] = [];
  const { routes: appRoutes, calls } = fakeApplications(apps);
  const j = () => job({ status, match_score: drafted ? 80 : null });
  const routes: Record<string, Reply | Handler> = {
    ...appRoutes,
    "GET /settings/onboarding": ONBOARDED,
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
      d = draft({ ...opts.draft, status: "approved", approved_at: "2026-01-01T13:00:00Z", pdf: PDF });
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
