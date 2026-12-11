// Made-up API data for the mocked state tests. No real CV or job data.
import type { Job, JobListItem, MasterCV, TailoredDraft } from "../src/lib/types";

export const API = process.env.E2E_API_URL ?? "http://localhost:8000";

const now = "2026-01-01T12:00:00Z";
export const JOB_ID = "00000000-0000-4000-8000-00000000f001";
export const DRAFT_ID = "00000000-0000-4000-8000-00000000d001";
export const CV_ID = "00000000-0000-4000-8000-00000000c001";

export function job(patch: Partial<Job> = {}): Job {
  return {
    id: JOB_ID,
    title: "ZZ Fixture Backend Engineer",
    company: "ZZ Fixture Co",
    location: "Remote",
    source: "manual",
    source_url: "https://example.invalid/zz-fixture",
    status: "in_review",
    error: null,
    fetched_on: "2026-01-01",
    created_at: now,
    updated_at: now,
    match_score: 80,
    revision_count: 1,
    description: "We need a backend engineer who knows Python, FastAPI and PostgreSQL.",
    ...patch,
  };
}

export const listItem = (j: Job): JobListItem => {
  const { description: _d, ...rest } = j; // eslint-disable-line @typescript-eslint/no-unused-vars
  return rest;
};

export function draft(patch: Partial<TailoredDraft> = {}): TailoredDraft {
  const content = {
    summary: "Backend engineer who builds Python APIs.",
    experience: [
      {
        ref_id: "exp-1",
        bullets: [{ text: "Built a FastAPI service on PostgreSQL.", source_ids: ["exp-1-h1"], keywords_used: [] }],
      },
    ],
    projects: [],
    skills_to_emphasize: ["Python"],
    added_keywords: [],
    matched_keywords: ["Python", "FastAPI", "PostgreSQL"],
    missing_keywords: [],
    match_score: 80,
    cover_letter: "Dear team,\n\nI'd like to apply.\n",
  };
  return {
    id: DRAFT_ID,
    job_id: JOB_ID,
    revision: 1,
    status: "draft",
    model: "fixture-model",
    prompt_version: "fixture",
    match_score: 80,
    created_at: now,
    updated_at: now,
    approved_at: null,
    edited: false,
    master_cv_id: CV_ID,
    matched_keywords: content.matched_keywords,
    missing_keywords: [],
    content,
    ai_output: content,
    generation_meta: {},
    checks: { facts: [], style: [] },
    pdf: null,
    job_changed: false,
    ...patch,
  };
}

export const summary = (d: TailoredDraft) => {
  const {
    id,
    job_id,
    revision,
    status,
    model,
    prompt_version,
    match_score,
    created_at,
    updated_at,
    approved_at,
    edited,
  } = d;
  return {
    id,
    job_id,
    revision,
    status,
    model,
    prompt_version,
    match_score,
    created_at,
    updated_at,
    approved_at,
    edited,
  };
};

export const cv: MasterCV = {
  id: CV_ID,
  label: "fixture",
  version: 1,
  is_active: true,
  created_at: now,
  updated_at: now,
  data: {
    basics: { name: "Test Person", email: "test@example.invalid", links: [] },
    skills: [{ category: "Languages", keywords: ["Python"] }],
    experience: [
      {
        id: "exp-1",
        company: "Example Ltd",
        title: "Engineer",
        start: "2020-01",
        tech: ["Python"],
        highlights: [{ id: "exp-1-h1", text: "Built a FastAPI service.", metrics: [], keywords: ["FastAPI"] }],
      },
    ],
    projects: [],
    education: [],
    certifications: [],
    languages: [],
  },
};
