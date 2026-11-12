// Mirrors backend/app/models and backend/app/schemas/tailoring.py.
// Keep in sync by hand for now; consider generating from FastAPI's OpenAPI later.

export type JobStatus = "queued" | "analyzing" | "in_review" | "approved" | "rejected" | "failed";
export type DraftStatus = "draft" | "approved" | "superseded";

export interface Job {
  id: string;
  title: string;
  company: string;
  location: string | null;
  source: string;
  source_url: string | null;
  description: string;
  status: JobStatus;
  error: string | null;
  fetched_on: string;
  created_at: string;
  updated_at: string;
}

export interface TailoredBullet {
  text: string;
  source_ids: string[];
  keywords_used: string[];
}

export interface TailoredSection {
  ref_id: string;
  bullets: TailoredBullet[];
}

export interface TailoredContent {
  summary: string;
  experience: TailoredSection[];
  projects: TailoredSection[];
  skills_to_emphasize: string[];
  matched_keywords: string[];
  missing_keywords: string[];
  match_score: number;
  cover_letter: string;
}

export interface TailoredDraft {
  id: string;
  job_id: string;
  master_cv_id: string;
  revision: number;
  status: DraftStatus;
  model: string;
  prompt_version: string;
  ai_output: TailoredContent;
  content: TailoredContent;
  pdf_path: string | null;
  approved_at: string | null;
}
