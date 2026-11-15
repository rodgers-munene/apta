"use client";

import { useQueryClient } from "@tanstack/react-query";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { lastQueue, parseQueueParams, toApiParams } from "@/components/queue/useQueueParams";
import { Kbd, StatusBadge, useToast } from "@/components/ui";
import { useHotkeys } from "@/lib/hotkeys";
import { keys, TAILORABLE, useCv, useDraft, useJob, useJobDrafts, useJobs, useTailor } from "@/lib/queries";
import type { DraftSummary, Job, TailoredDraft } from "@/lib/types";

import { DraftPane } from "./DraftPane";
import { JobDescription } from "./JobDescription";

/** All bullet keys of a draft, for expanding every evidence panel at once. */
function bulletKeys(draft: TailoredDraft): string[] {
  const out: string[] = [];
  for (const kind of ["experience", "projects"] as const) {
    for (const s of draft.content[kind] ?? []) s.bullets.forEach((_, i) => out.push(`${kind}/${s.ref_id}/${i}`));
  }
  return out;
}

export function ReviewView({ jobId }: { jobId: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const toast = useToast();
  const qc = useQueryClient();

  const job = useJob(jobId);
  const drafts = useJobDrafts(jobId);
  const tailor = useTailor();

  // ?rev=N picks a revision; default is the newest.
  const rev = Number(search.get("rev")) || undefined;
  const summary: DraftSummary | undefined = drafts.data?.find((d) => d.revision === rev) ?? drafts.data?.[0];
  const draft = useDraft(summary?.id);
  const cv = useCv(draft.data?.master_cv_id);

  // When tailoring finishes, fetch the new revision.
  const status = job.data?.status;
  const prevStatus = useRef(status);
  useEffect(() => {
    if (prevStatus.current === "analyzing" && status !== "analyzing") {
      void qc.invalidateQueries({ queryKey: keys.jobDrafts(jobId) });
    }
    prevStatus.current = status;
  }, [status, jobId, qc]);

  // [ and ] follow the queue you came from (its filters and sort).
  // sessionStorage is read after mount (it doesn't exist on the server); until then
  // the queue isn't fetched, so a default-queue placeholder can't steer the keys.
  const [queueQs, setQueueQs] = useState<string | null>(null);
  useEffect(() => setQueueQs(lastQueue()), []);
  const queue = useJobs(
    useMemo(() => toApiParams(parseQueueParams(new URLSearchParams(queueQs ?? ""))), [queueQs]),
    { enabled: queueQs !== null },
  );
  const queueReady = queue.isSuccess && !queue.isPlaceholderData;
  const items = queueReady ? queue.data.items : [];
  const pos = items.findIndex((j) => j.id === jobId);
  const go = (delta: number) => {
    if (!queueReady) return;
    if (pos < 0) return toast("This job isn't in the current queue view.");
    const next = items[pos + delta];
    if (!next) return toast(delta > 0 ? "Last job in the queue." : "First job in the queue.");
    router.push(`/jobs/${next.id}`);
  };
  const backToQueue = () => router.push(queueQs ? `/?${queueQs}` : "/");

  // Evidence panels: open/closed per bullet; reset when the draft changes.
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  useEffect(() => setExpanded(new Set()), [draft.data?.id]);
  const toggle = (key: string) =>
    setExpanded((s) => {
      const n = new Set(s);
      if (!n.delete(key)) n.add(key);
      return n;
    });
  const toggleAll = () => {
    if (!draft.data) return;
    const all = bulletKeys(draft.data);
    setExpanded((s) => (s.size >= all.length ? new Set() : new Set(all)));
  };

  const setRev = (r: number) => {
    const sp = new URLSearchParams(search);
    if (r === drafts.data?.[0]?.revision) sp.delete("rev");
    else sp.set("rev", String(r));
    const qs = sp.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  };

  const startTailor = () => {
    const j = job.data;
    if (!j) return;
    if (!TAILORABLE.includes(j.status) || j.status === "in_review") {
      return toast(
        j.status === "in_review"
          ? "Already tailored. Regenerating isn't available here yet."
          : `Can't tailor a job that is ${j.status}.`,
      );
    }
    tailor.mutate({ id: j.id }, { onSuccess: () => toast("Tailoring…", "ok") });
  };

  useHotkeys(
    [
      { keys: "[", description: "Previous job in the queue", group: "Review", handler: () => go(-1) },
      { keys: "]", description: "Next job in the queue", group: "Review", handler: () => go(1) },
      { keys: "e", description: "Show or hide all evidence", group: "Review", handler: toggleAll },
      { keys: ["escape", "u"], description: "Back to the queue", group: "Review", handler: backToQueue },
      { keys: "t", description: "Tailor (queued or failed job)", group: "Review", handler: startTailor },
    ],
    [],
  );

  if (job.isError) {
    return (
      <p role="alert" className="p-4 text-danger">
        Couldn&apos;t load the job: {job.error.message}
      </p>
    );
  }
  if (!job.data) return <p className="p-4 text-fg-muted">Loading…</p>;

  const d = draft.data;
  return (
    <div className="flex h-full flex-col">
      <Header
        job={job.data}
        draft={d}
        revisions={drafts.data ?? []}
        onRev={setRev}
        position={pos >= 0 ? `${pos + 1} / ${items.length}` : undefined}
        onBack={backToQueue}
      />
      {d && (d.checks.facts.length > 0 || d.checks.style.length > 0) && <Checks draft={d} />}
      <div className="grid min-h-0 flex-1 grid-cols-2 divide-x divide-border">
        <section aria-label="Job description" className="min-h-0 overflow-auto" data-pane="job">
          <JobDescription job={job.data} matched={d?.matched_keywords ?? []} missing={d?.missing_keywords ?? []} />
        </section>
        <section aria-label="Tailored draft" className="min-h-0 overflow-auto" data-pane="draft">
          {d ? (
            <DraftPane draft={d} cv={cv.data?.data} expanded={expanded} onToggle={toggle} />
          ) : (
            <EmptyDraft job={job.data} loading={drafts.isPending || (!!summary && draft.isPending)} />
          )}
        </section>
      </div>
      <footer className="flex h-7 items-center gap-4 border-t border-border px-4 text-xs text-fg-muted">
        <span className="flex items-center gap-1">
          <Kbd keys="[" />
          <Kbd keys="]" /> prev/next job
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="e" /> evidence
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="escape" /> queue
        </span>
        <span className="ml-auto flex items-center gap-1">
          <Kbd keys="?" /> all shortcuts
        </span>
      </footer>
    </div>
  );
}

function Header({
  job,
  draft,
  revisions,
  onRev,
  position,
  onBack,
}: {
  job: Job;
  draft: TailoredDraft | undefined;
  revisions: DraftSummary[];
  onRev: (r: number) => void;
  position?: string;
  onBack: () => void;
}) {
  return (
    <div className="border-b border-border px-4 py-2">
      <div className="flex items-center gap-3">
        <button type="button" onClick={onBack} className="text-fg-muted hover:text-fg" title="Back to the queue (Esc)">
          ← Queue
        </button>
        {position && <span className="text-xs text-fg-muted tabular-nums">{position}</span>}
        <h1 className="min-w-0 truncate text-sm font-semibold" title={job.title}>
          {job.title}
          <span className="ml-2 font-normal text-fg-muted">
            {job.company}
            {job.location ? ` · ${job.location}` : ""}
          </span>
        </h1>
        <StatusBadge status={job.status} />
        {draft && (
          <span className="ml-auto flex shrink-0 items-center gap-3 text-xs text-fg-muted">
            <span>
              Match <strong className="text-sm text-fg tabular-nums">{draft.match_score ?? "–"}</strong>
            </span>
            <label className="flex items-center gap-1">
              Revision
              <select
                value={draft.revision}
                onChange={(e) => onRev(Number(e.target.value))}
                className="h-6 rounded border border-border bg-bg px-1 text-fg"
              >
                {revisions.map((r) => (
                  <option key={r.id} value={r.revision}>
                    r{r.revision} · {r.status}
                    {r.match_score != null ? ` · ${r.match_score}` : ""}
                    {r.edited ? " · edited" : ""}
                  </option>
                ))}
              </select>
            </label>
            <StatusBadge status={draft.status} />
            <span title={`prompt ${draft.prompt_version}`}>{draft.model}</span>
          </span>
        )}
      </div>
      {job.status === "failed" && job.error && (
        <p className="mt-1 text-xs text-danger">Tailoring failed: {job.error}</p>
      )}
      {draft && draft.missing_keywords.length > 0 && (
        <div className="mt-1.5 flex flex-wrap items-center gap-1 text-xs" data-testid="missing-keywords">
          <span className="mr-1 text-fg-muted">Missing from your CV:</span>
          {draft.missing_keywords.map((k) => (
            <span key={k} className="rounded border border-danger/40 px-1.5 text-danger">
              {k}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function Checks({ draft }: { draft: TailoredDraft }) {
  const { facts, style } = draft.checks;
  return (
    <details className="border-b border-border px-4 py-1.5 text-xs" open={facts.length > 0}>
      <summary className="cursor-default text-fg-muted">
        Checks:{" "}
        <span className={facts.length ? "text-danger" : ""}>
          {facts.length} fact {facts.length === 1 ? "warning" : "warnings"}
        </span>
        , <span className={style.length ? "text-warn" : ""}>{style.length} style</span>
      </summary>
      <ul className="mt-1 grid gap-0.5">
        {facts.map((f, i) => (
          <li key={`f${i}`} className="text-danger">
            {f}
          </li>
        ))}
        {style.map((s, i) => (
          <li key={`s${i}`} className="text-warn">
            {s}
          </li>
        ))}
      </ul>
    </details>
  );
}

function EmptyDraft({ job, loading }: { job: Job; loading: boolean }) {
  if (loading) return <p className="p-4 text-fg-muted">Loading draft…</p>;
  const text: Record<string, string> = {
    analyzing: "Tailoring… this updates by itself.",
    queued: "Not tailored yet. Press t to tailor it.",
    failed: "Tailoring failed (see above). Press t to try again.",
  };
  return <p className="p-4 text-fg-muted">{text[job.status] ?? "No draft."}</p>;
}
