import type { Route } from "@playwright/test";

import type { Application, ApplicationStatus } from "../src/lib/types";
import { cv, DRAFT_ID, JOB_ID } from "./fixtures";
import { mockApi } from "./mock";

/** Made-up applications and an in-memory stand-in for the applications API. */

export const APP_ID = "00000000-0000-4000-8000-00000000a001";
export const APP_ID2 = "00000000-0000-4000-8000-00000000a002";
export const JOB_ID2 = "00000000-0000-4000-8000-00000000f002";
const NEXT: Record<ApplicationStatus, ApplicationStatus[]> = {
  applied: ["interviewing", "offer", "rejected", "withdrawn"],
  interviewing: ["offer", "rejected", "withdrawn"],
  offer: ["rejected", "withdrawn"],
  rejected: [],
  withdrawn: [],
};

export function application(patch: Partial<Application> = {}): Application {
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
export function fakeApplications(apps: Application[]) {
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
      const limit = Number(sp.get("limit") ?? 50);
      const offset = Number(sp.get("offset") ?? 0);
      return { json: { items: items.slice(offset, offset + limit), total: items.length, limit, offset, counts } };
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
