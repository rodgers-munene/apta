// Made-up Settings data shared by the mocked tests. No real settings.
import type { SettingsRead, SettingsValues } from "../src/lib/types";

export const fallback: SettingsValues = {
  schedule: { sources: [], first_hour: 6, every_hours: 6, utc_offset_hours: 3, record_postings: false },
  ingestion: {
    max_age_days: 14,
    dedupe_days: 30,
    title_keywords: [],
    search_terms: ["ZZ python"],
    jobindex_max_details: 40,
  },
  search: {
    threshold: 40,
    target_titles: [],
    levels: ["mid", "senior"],
    years_experience: null,
    remote_only: false,
    onsite_locations: [],
    blocked_titles: ["ZZ intern", "ZZ sales"],
    blocked_keywords: [],
    skip_companies: [],
    max_age_days: null,
    employment_types: { full_time: true, part_time: true, contract: true, internship: true },
    extra_skills: [],
    ignore_skills: [],
    weights: { skills: 40, title: 25, seniority: 15, freshness: 10, remote: 10 },
  },
  companies: { greenhouse: [], lever: [], ashby: [], workable: [] },
  auto_tailor: { top_n: 0, daily_token_limit: 0 },
  alerts: { label: "ZZ-alerts", lookback_days: 3, max_descriptions: 30 },
  resume: { page_size: "A4", max_pages: 2, omit_skill_groups: [] },
};

export const GROUPS = ["schedule", "ingestion", "auto_tailor", "alerts", "resume"] as const;

export function initial(): SettingsRead {
  const values: SettingsValues = structuredClone(fallback);
  values.schedule.sources = ["remotive"];
  values.search.threshold = 50;
  values.search.blocked_titles = ["ZZ intern"];
  values.companies.greenhouse = [{ slug: "zzfixture", name: null }];
  const source: Record<string, "saved" | "env" | "default" | "file"> = {};
  for (const g of GROUPS) for (const f of Object.keys(fallback[g])) source[`${g}.${f}`] = "default";
  source["schedule.sources"] = "saved";
  source["alerts.label"] = "env";
  source.search = "saved";
  source.companies = "saved";
  return { values, fallback: structuredClone(fallback), source, updated_at: {}, warnings: [] };
}

export const SECRETS = {
  groq: { own_key: false, source: "shared", daily_tokens: 50000, used_24h: 1200 },
  imap: { source: "none", host: "", port: 993, user: "", password_set: false },
  can_save: true,
};
