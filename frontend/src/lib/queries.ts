"use client";

// TanStack Query hooks for every endpoint the UI uses. Components call these,
// never `client` directly, so caching, polling and invalidation live in one place.
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { client, isNotFound, unwrap } from "./api";
import type {
  Application,
  ApplicationCreate,
  ApplicationPage,
  ApplicationUpdate,
  CompanyCheckRequest,
  CVImport,
  ImapWrite,
  OnboardingAnswers,
  JobCreate,
  JobListItem,
  JobPage,
  JobStatus,
  JobUpdate,
  MasterCVCreate,
  operations,
  SearchPrefs,
  SettingsPatch,
  StatusChange,
  TailoredContentInput,
} from "./types";

export type JobsParams = NonNullable<operations["list_jobs_jobs_get"]["parameters"]["query"]>;
export type ApplicationsParams = NonNullable<operations["list_applications_applications_get"]["parameters"]["query"]>;

/** How often to re-fetch while a job is being tailored. */
export const POLL_MS = 2000;

export const keys = {
  jobs: ["jobs"] as const,
  jobList: (params: JobsParams) => ["jobs", "list", params] as const,
  job: (id: string) => ["jobs", "detail", id] as const,
  jobDrafts: (id: string) => ["jobs", "detail", id, "drafts"] as const,
  draft: (id: string) => ["drafts", id] as const,
  cv: (id: string) => ["cv", id] as const,
  activeCv: ["cv", "active"] as const,
  cvVersions: ["cv", "versions"] as const,
  jobSources: ["jobs", "sources"] as const,
  ingestRuns: ["ingest", "runs"] as const,
  ingestSources: ["ingest", "sources"] as const,
  settings: ["settings"] as const,
  secrets: ["settings", "secrets"] as const,
  onboarding: ["settings", "onboarding"] as const,
  searchPreview: (prefs: SearchPrefs | undefined) => ["settings", "search-preview", prefs] as const,
  applications: ["applications"] as const,
  applicationList: (params: ApplicationsParams) => ["applications", "list", params] as const,
  application: (id: string) => ["applications", "detail", id] as const,
  jobApplication: (jobId: string) => ["applications", "job", jobId] as const,
  me: ["auth", "me"] as const,
  users: ["auth", "users"] as const,
};

const isBusy = (status: JobStatus | undefined) => status === "analyzing";

/** Statuses POST /jobs/{id}/tailor accepts (backend: pipeline.TAILORABLE). */
export const TAILORABLE: readonly JobStatus[] = ["queued", "in_review", "failed"];
/** Statuses that may be rejected by hand (backend: MANUAL_TRANSITIONS). */
export const REJECTABLE: readonly JobStatus[] = ["queued", "in_review", "failed"];

// --- reads ---------------------------------------------------------------------------

/** One page of GET /jobs, for useJobs and for fetching a neighbouring page (the review screen's [ and ]). */
export const jobsQuery = (params: JobsParams) => ({
  queryKey: keys.jobList(params),
  queryFn: ({ signal }: { signal?: AbortSignal }) =>
    unwrap<JobPage>(client.GET("/jobs", { params: { query: params }, signal })),
});

export function useJobs(params: JobsParams = {}, { enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    enabled,
    ...jobsQuery(params),
    placeholderData: keepPreviousData,
    // Poll only while something is being tailored; idle queues cost nothing.
    refetchInterval: (q) => (q.state.data?.items.some((j: JobListItem) => j.status === "analyzing") ? POLL_MS : false),
  });
}

export function useJob(id: string) {
  return useQuery({
    queryKey: keys.job(id),
    queryFn: ({ signal }) => unwrap(client.GET("/jobs/{job_id}", { params: { path: { job_id: id } }, signal })),
    refetchInterval: (q) => (isBusy(q.state.data?.status) ? POLL_MS : false),
  });
}

export function useJobDrafts(id: string) {
  return useQuery({
    queryKey: keys.jobDrafts(id),
    queryFn: ({ signal }) => unwrap(client.GET("/jobs/{job_id}/drafts", { params: { path: { job_id: id } }, signal })),
  });
}

export function useDraft(id: string | undefined) {
  return useQuery({
    queryKey: keys.draft(id ?? ""),
    queryFn: ({ signal }) => unwrap(client.GET("/drafts/{draft_id}", { params: { path: { draft_id: id! } }, signal })),
    enabled: !!id,
  });
}

/**
 * The CV new drafts are tailored from. `data: null` means there is none (404),
 * so tailoring will fail; other errors (API down) stay errors.
 */
export function useActiveCv() {
  return useQuery({
    queryKey: keys.activeCv,
    queryFn: async ({ signal }) => {
      try {
        return await unwrap(client.GET("/cv/active", { signal }));
      } catch (e) {
        if (isNotFound(e)) return null;
        throw e;
      }
    },
    staleTime: 60_000,
  });
}

/** A master-CV version. Versions are immutable, so it is fetched once. */
export function useCv(id: string | undefined) {
  return useQuery({
    queryKey: keys.cv(id ?? ""),
    queryFn: ({ signal }) => unwrap(client.GET("/cv/{cv_id}", { params: { path: { cv_id: id! } }, signal })),
    enabled: !!id,
    staleTime: Infinity,
  });
}

/** Every master-CV version, newest first, with how many drafts used each. */
export function useCvVersions() {
  return useQuery({
    queryKey: keys.cvVersions,
    queryFn: ({ signal }) => unwrap(client.GET("/cv/versions", { signal })),
  });
}

/** Sources that have jobs, with counts, for the queue filter. */
export function useJobSources() {
  return useQuery({
    queryKey: keys.jobSources,
    queryFn: ({ signal }) => unwrap(client.GET("/jobs/sources", { signal })),
    staleTime: 60_000,
  });
}

/** Sources Apta can fetch from, and which ones the schedule runs. */
export function useIngestSources() {
  return useQuery({
    queryKey: keys.ingestSources,
    queryFn: ({ signal }) => unwrap(client.GET("/ingest/sources", { signal })),
    staleTime: Infinity,
  });
}

/** Recent ingest runs, newest first. Polls while one is still running. */
export function useIngestRuns(limit = 100) {
  return useQuery({
    queryKey: [...keys.ingestRuns, limit],
    queryFn: ({ signal }) => unwrap(client.GET("/ingest/runs", { params: { query: { limit } }, signal })),
    refetchInterval: (q) => (q.state.data?.some((r) => !r.finished_at) ? POLL_MS : false),
  });
}

/** Every setting the Settings page edits, with where each value comes from. */
export function useSettings() {
  return useQuery({
    queryKey: keys.settings,
    queryFn: ({ signal }) => unwrap(client.GET("/settings", { signal })),
    staleTime: Infinity,
  });
}

export function useSecrets() {
  return useQuery({
    queryKey: keys.secrets,
    queryFn: ({ signal }) => unwrap(client.GET("/settings/secrets", { signal })),
  });
}

/** The last 7 days of ingested jobs rescored with unsaved preferences. */
export function useSearchPreview(prefs: SearchPrefs | undefined) {
  return useQuery({
    enabled: !!prefs,
    queryKey: keys.searchPreview(prefs),
    queryFn: ({ signal }) => unwrap(client.POST("/settings/search/preview", { body: prefs!, signal })),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  });
}

export function useApplications(params: ApplicationsParams = {}) {
  return useQuery({
    queryKey: keys.applicationList(params),
    queryFn: ({ signal }) =>
      unwrap<ApplicationPage>(client.GET("/applications", { params: { query: params }, signal })),
    placeholderData: keepPreviousData,
  });
}

export function useApplication(id: string | undefined) {
  return useQuery({
    queryKey: keys.application(id ?? ""),
    queryFn: ({ signal }) =>
      unwrap(client.GET("/applications/{application_id}", { params: { path: { application_id: id! } }, signal })),
    enabled: !!id,
  });
}

/** A job's application; `data: null` means you haven't recorded one (404). */
export function useJobApplication(jobId: string, { enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    enabled,
    queryKey: keys.jobApplication(jobId),
    queryFn: async ({ signal }) => {
      try {
        return await unwrap(client.GET("/jobs/{job_id}/application", { params: { path: { job_id: jobId } }, signal }));
      } catch (e) {
        if (isNotFound(e)) return null;
        throw e;
      }
    },
  });
}

// --- writes --------------------------------------------------------------------------

/** Resolves to the job and whether it is new (false: its source URL was already known). */
export function useCreateJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: JobCreate) => {
      const call = client.POST("/jobs", { body });
      const job = await unwrap(call);
      return { job, created: (await call).response.status === 201 };
    },
    meta: { inlineError: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.jobs }),
  });
}

export function useSetJobStatus() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, status }: { id: string; status: JobStatus }) =>
      unwrap(client.PATCH("/jobs/{job_id}", { params: { path: { job_id: id } }, body: { status } })),
    onSuccess: (job) => {
      qc.setQueryData(keys.job(job.id), job);
      return qc.invalidateQueries({ queryKey: keys.jobs });
    },
  });
}

/** Edit a job's details (title, company, location, description). The API refuses while it is analyzing or approved. */
export function useUpdateJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string } & Pick<JobUpdate, "title" | "company" | "location" | "description">) =>
      unwrap(client.PATCH("/jobs/{job_id}", { params: { path: { job_id: id } }, body })),
    meta: { inlineError: true },
    onSuccess: (job) => {
      qc.setQueryData(keys.job(job.id), job);
      // Drafts say whether the job changed after they were tailored.
      void qc.invalidateQueries({ queryKey: ["drafts"] });
      return qc.invalidateQueries({ queryKey: keys.jobs });
    },
  });
}

export type DraftLanguage = "en" | "fr";

/** The language a draft was written in (drafts from before the option are English). */
export function draftLanguage(meta: Record<string, unknown> | undefined): DraftLanguage {
  return meta?.language === "fr" ? "fr" : "en";
}

export function useTailor() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, instructions, language }: { id: string; instructions?: string; language?: DraftLanguage }) =>
      unwrap(
        client.POST("/jobs/{job_id}/tailor", {
          params: { path: { job_id: id } },
          body: instructions || language ? { instructions: instructions || null, language: language ?? "en" } : undefined,
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.jobs }),
  });
}

export function useSaveDraftContent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, content }: { id: string; content: TailoredContentInput }) =>
      unwrap(client.PATCH("/drafts/{draft_id}/content", { params: { path: { draft_id: id } }, body: content })),
    // The review screen shows save errors next to the editor.
    meta: { inlineError: true },
    onSuccess: (draft) => {
      qc.setQueryData(keys.draft(draft.id), draft);
      // The revision list shows whether a draft was edited.
      return qc.invalidateQueries({ queryKey: keys.jobDrafts(draft.job_id) });
    },
  });
}

export function useApproveDraft() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(client.POST("/drafts/{draft_id}/approve", { params: { path: { draft_id: id } } })),
    // The review screen shows a failed render next to the draft.
    meta: { inlineError: true },
    onSuccess: (draft) => {
      qc.setQueryData(keys.draft(draft.id), draft);
      return qc.invalidateQueries({ queryKey: keys.jobs });
    },
  });
}

/** Copy an approved draft to a new editable revision; the job goes back to in_review. */
export function useReopenDraft() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(client.POST("/drafts/{draft_id}/reopen", { params: { path: { draft_id: id } } })),
    onSuccess: (draft) => {
      qc.setQueryData(keys.draft(draft.id), draft);
      void qc.invalidateQueries({ queryKey: ["drafts"] });
      return qc.invalidateQueries({ queryKey: keys.jobs });
    },
  });
}

/** Fetch now. `sources` omitted runs the scheduled ones. Runs finish in the background. */
export function useIngestNow() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (sources?: string[]) =>
      unwrap(client.POST("/ingest/run", { body: sources?.length ? { sources } : undefined })),
    meta: { inlineError: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.ingestRuns }),
  });
}

/** Save only what changed; `null` resets a field or a whole document. */
export function useSaveSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (patch: SettingsPatch) => unwrap(client.PATCH("/settings", { body: patch })),
    // The Settings page shows errors next to the fields.
    meta: { inlineError: true },
    onSuccess: (data) => {
      qc.setQueryData(keys.settings, data);
      void qc.invalidateQueries({ queryKey: ["settings", "search-preview"] });
      return qc.invalidateQueries({ queryKey: keys.ingestSources });
    },
  });
}

/** Whether the first-run wizard is needed, and answers suggested from the CV. */
export function useOnboarding({ enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    enabled,
    queryKey: keys.onboarding,
    queryFn: ({ signal }) => unwrap(client.GET("/settings/onboarding", { signal })),
  });
}

/** The wizard's answers saved as search preferences, search terms and the schedule's sources. */
export function useSaveOnboarding() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (answers: OnboardingAnswers) => unwrap(client.POST("/settings/onboarding", { body: answers })),
    meta: { inlineError: true },
    onSuccess: (data) => {
      qc.setQueryData(keys.settings, data.settings);
      void qc.invalidateQueries({ queryKey: keys.onboarding });
      return qc.invalidateQueries({ queryKey: keys.ingestSources });
    },
  });
}

/** A CV read from a PDF or Word file by Groq; nothing is saved until the user saves the form. */
export async function importCvFile(file: File): Promise<CVImport> {
  return unwrap(
    client.POST("/cv/import", {
      body: { file: file as unknown as string },
      bodySerializer: (body) => {
        const form = new FormData();
        form.append("file", body.file as unknown as Blob, file.name);
        return form;
      },
    }),
  );
}

/** Save or remove the user's own Groq key or alerts mailbox; the response never holds them. */
export function useSaveSecret() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (
      a:
        { kind: "groq"; api_key: string } | { kind: "imap"; body: ImapWrite } | { kind: "groq" | "imap"; remove: true },
    ) => {
      if ("remove" in a)
        return unwrap(client.DELETE(a.kind === "groq" ? "/settings/secrets/groq" : "/settings/secrets/imap"));
      if (a.kind === "groq") return unwrap(client.PUT("/settings/secrets/groq", { body: { api_key: a.api_key } }));
      return unwrap(client.PUT("/settings/secrets/imap", { body: a.body }));
    },
    meta: { inlineError: true },
    onSuccess: (data) => {
      qc.setQueryData(keys.secrets, data);
    },
  });
}

export function useTestConnection() {
  return useMutation({
    mutationFn: (which: "groq" | "imap") =>
      unwrap(client.POST(which === "groq" ? "/settings/test/groq" : "/settings/test/imap")),
    meta: { inlineError: true },
  });
}

/** Fetch one company board once to check the slug. */
export function useCheckCompany() {
  return useMutation({
    mutationFn: (body: CompanyCheckRequest) => unwrap(client.POST("/settings/companies/check", { body })),
    meta: { inlineError: true },
  });
}

/** Save a new master-CV version (old versions are never changed). */
export function useCreateCv() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: MasterCVCreate) => unwrap(client.POST("/cv", { body })),
    meta: { inlineError: true },
    onSuccess: (cv) => {
      qc.setQueryData(keys.cv(cv.id), cv);
      void qc.invalidateQueries({ queryKey: keys.activeCv });
      return qc.invalidateQueries({ queryKey: keys.cvVersions });
    },
  });
}

/** Make an older version the one new drafts are tailored from. */
export function useActivateCv() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => unwrap(client.POST("/cv/{cv_id}/activate", { params: { path: { cv_id: id } } })),
    onSuccess: (cv) => {
      qc.setQueryData(keys.cv(cv.id), cv);
      void qc.invalidateQueries({ queryKey: keys.activeCv });
      return qc.invalidateQueries({ queryKey: keys.cvVersions });
    },
  });
}

// --- applications ------------------------------------------------------------------------

/** After any application write: cache the new state, refresh lists and counts. */
function useApplicationWrite() {
  const qc = useQueryClient();
  return (app: Application) => {
    qc.setQueryData(keys.application(app.id), app);
    qc.setQueryData(keys.jobApplication(app.job_id), app);
    return qc.invalidateQueries({ queryKey: keys.applications, predicate: (q) => q.queryKey[1] === "list" });
  };
}

export function useCreateApplication() {
  const written = useApplicationWrite();
  return useMutation({
    mutationFn: ({ jobId, body }: { jobId: string; body: ApplicationCreate }) =>
      unwrap(client.POST("/jobs/{job_id}/application", { params: { path: { job_id: jobId } }, body })),
    meta: { inlineError: true },
    onSuccess: written,
  });
}

export function useUpdateApplication() {
  const written = useApplicationWrite();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: ApplicationUpdate }) =>
      unwrap(client.PATCH("/applications/{application_id}", { params: { path: { application_id: id } }, body })),
    onSuccess: written,
  });
}

export function useChangeApplicationStatus() {
  const written = useApplicationWrite();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: StatusChange }) =>
      unwrap(client.POST("/applications/{application_id}/status", { params: { path: { application_id: id } }, body })),
    onSuccess: written,
  });
}

export function useUndoApplicationStatus() {
  const written = useApplicationWrite();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(client.DELETE("/applications/{application_id}/status/last", { params: { path: { application_id: id } } })),
    onSuccess: written,
  });
}

/** Pin the job's newer approved revision as what was sent (after reopening and approving again). */
export function useRepinApplication() {
  const written = useApplicationWrite();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(client.POST("/applications/{application_id}/repin", { params: { path: { application_id: id } } })),
    meta: { inlineError: true },
    onSuccess: written,
  });
}

export function useDeleteApplication() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id }: { id: string; jobId: string }) => {
      await unwrap(client.DELETE("/applications/{application_id}", { params: { path: { application_id: id } } }));
    },
    onSuccess: (_, { id, jobId }) => {
      qc.removeQueries({ queryKey: keys.application(id) });
      qc.setQueryData(keys.jobApplication(jobId), null);
      return qc.invalidateQueries({ queryKey: keys.applications, predicate: (q) => q.queryKey[1] === "list" });
    },
  });
}

/** Who is signed in. A 401 sends the browser to /signin (see providers.tsx). */
export function useMe({ enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: keys.me,
    queryFn: ({ signal }) => unwrap(client.GET("/auth/me", { signal })),
    staleTime: Infinity,
    enabled,
  });
}

/** Ends the session; the caller then leaves for /signin. */
export function useSignOut() {
  return useMutation({
    mutationFn: () => unwrap(client.POST("/auth/logout")),
  });
}

// --- people (admins only) -------------------------------------------------------------

/** Everyone invited, oldest first. */
export function useUsers({ enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: keys.users,
    queryFn: ({ signal }) => unwrap(client.GET("/auth/users", { signal })),
    enabled,
  });
}

/** Invite someone by their Google account's email. A row in users is the invite. */
export function useInviteUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (email: string) => unwrap(client.POST("/auth/users", { body: { email } })),
    meta: { inlineError: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.users }),
  });
}

/** Remove someone and everything of theirs. Can't be undone. */
export function useRemoveUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (user_id: string) =>
      unwrap(client.DELETE("/auth/users/{user_id}", { params: { path: { user_id } } })),
    meta: { inlineError: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.users }),
  });
}
