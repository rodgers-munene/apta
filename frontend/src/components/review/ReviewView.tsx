"use client";

import { useQueryClient } from "@tanstack/react-query";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import {
  lastQueue,
  parseQueueParams,
  queueQueryString,
  rememberQueue,
  toApiParams,
} from "@/components/queue/useQueueParams";
import { Button, cn, Dialog, Kbd, PAGE_SIZE, Spinner, StatePanel, StatusBadge, useToast } from "@/components/ui";
import { ApiError, isUnreachable, urls } from "@/lib/api";
import { useHotkeys } from "@/lib/hotkeys";
import { remoteLabel, scoreReasons, sourceLabel } from "@/lib/jobLabels";
import { useIsMobile } from "@/lib/useIsMobile";
import {
  keys,
  TAILORABLE,
  useApproveDraft,
  useCv,
  useDraft,
  useJob,
  jobsQuery,
  useJobDrafts,
  useJobs,
  useReopenDraft,
  useTailor,
  draftLanguage,
  type DraftLanguage,
} from "@/lib/queries";
import type { DraftSummary, Job, TailoredDraft } from "@/lib/types";

import { ApplicationBar } from "./ApplicationBar";
import { CoverLetterTab } from "./CoverLetterTab";
import { DiffView } from "./DiffView";
import { DraftEditor } from "./DraftEditor";
import { DraftPane } from "./DraftPane";
import { JobDescription } from "./JobDescription";
import { PdfTab } from "./PdfTab";
import { RegenerateDialog } from "./RegenerateDialog";
import { fromEditable, useDraftEditor, type SaveState } from "./useDraftEditor";

/** "job" is a tab only on a phone; on a wider screen the job sits beside the draft. */
type Tab = "job" | "bullets" | "cover" | "pdf";
const TABS: { id: Tab; label: string; key?: string }[] = [
  { id: "bullets", label: "Bullets", key: "1" },
  { id: "cover", label: "Cover letter", key: "2" },
  { id: "pdf", label: "PDF", key: "3" },
];
const PHONE_TABS: typeof TABS = [{ id: "job", label: "Job" }, ...TABS];

const isTextField = (el: Element | null) =>
  el instanceof HTMLTextAreaElement ||
  (el instanceof HTMLInputElement && el.type === "text") ||
  el instanceof HTMLSelectElement;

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
  const mobile = useIsMobile();

  const job = useJob(jobId);
  const drafts = useJobDrafts(jobId);
  const tailor = useTailor();
  const approve = useApproveDraft();
  const reopen = useReopenDraft();

  // ?rev=N picks a revision; default is the newest.
  const rev = Number(search.get("rev")) || undefined;
  const summary: DraftSummary | undefined = drafts.data?.find((d) => d.revision === rev) ?? drafts.data?.[0];
  const draft = useDraft(summary?.id);
  const cv = useCv(draft.data?.master_cv_id);
  const editor = useDraftEditor(draft.data);
  const working = useMemo(() => (editor.content ? fromEditable(editor.content) : undefined), [editor.content]);

  // The revision before the shown one, for the diff.
  const shownIdx = drafts.data?.findIndex((x) => x.id === summary?.id) ?? -1;
  const prevSummary = shownIdx >= 0 ? drafts.data?.[shownIdx + 1] : undefined;
  const [compare, setCompare] = useState(false);
  const prevDraft = useDraft(compare ? prevSummary?.id : undefined);

  const [tabState, setTab] = useState<Tab>("bullets");
  const tab: Tab = !mobile && tabState === "job" ? "bullets" : tabState;
  const [editing, setEditing] = useState(false);
  const [regenOpen, setRegenOpen] = useState(false);
  const [confirmApprove, setConfirmApprove] = useState(false);
  const [confirmReopen, setConfirmReopen] = useState(false);
  const coverRef = useRef<HTMLTextAreaElement>(null);

  // When tailoring finishes, fetch the new revision.
  const status = job.data?.status;
  const prevStatus = useRef(status);
  useEffect(() => {
    if (prevStatus.current === "analyzing" && status !== "analyzing") {
      void qc.invalidateQueries({ queryKey: keys.jobDrafts(jobId) });
    }
    prevStatus.current = status;
  }, [status, jobId, qc]);

  // After a regenerate, open the new revision with its diff.
  const regenFrom = useRef<number | null>(null);
  const newest = drafts.data?.[0]?.revision;
  useEffect(() => {
    if (regenFrom.current != null && newest != null && newest > regenFrom.current) {
      regenFrom.current = null;
      setTab("bullets");
      setCompare(true);
    }
  }, [newest]);

  // A different revision starts in read mode.
  const shownId = draft.data?.id;
  useEffect(() => setEditing(false), [shownId]);

  // [ and ] follow the queue you came from (its filters, sort and page), and carry on onto
  // the next or previous page at its edge; Back then returns to that page.
  // sessionStorage is read after mount (it doesn't exist on the server); until then
  // the queue isn't fetched, so a default-queue placeholder can't steer the keys.
  const [queueQs, setQueueQs] = useState<string | null>(null);
  useEffect(() => setQueueQs(lastQueue()), []);
  const queueParams = useMemo(() => parseQueueParams(new URLSearchParams(queueQs ?? "")), [queueQs]);
  const queue = useJobs(
    useMemo(() => toApiParams(queueParams), [queueParams]),
    { enabled: queueQs !== null },
  );
  const queueReady = queue.isSuccess && !queue.isPlaceholderData;
  const items = queueReady ? queue.data.items : [];
  const pos = items.findIndex((j) => j.id === jobId);
  const go = async (delta: number) => {
    if (!queueReady) return;
    if (pos < 0) return toast("This job isn't in the current queue view.");
    let next = items[pos + delta];
    let qs = queueQs ?? "";
    if (!next) {
      const page = queueParams.page + delta;
      if (page < 1 || (delta > 0 && queueParams.page * PAGE_SIZE >= queue.data.total))
        return toast(delta > 0 ? "Last job in the queue." : "First job in the queue.");
      const other = { ...queueParams, page };
      let found;
      try {
        found = await qc.fetchQuery(jobsQuery(toApiParams(other)));
      } catch {
        return toast(`Couldn't load page ${page} of the queue.`);
      }
      next = delta > 0 ? found.items[0] : found.items[found.items.length - 1];
      if (!next) return toast(delta > 0 ? "Last job in the queue." : "First job in the queue.");
      qs = queueQueryString(other);
    }
    if (!(await editor.flush())) return;
    if (qs !== queueQs) {
      rememberQueue(qs);
      setQueueQs(qs);
    }
    router.push(`/jobs/${next.id}`);
  };
  const backToQueue = () => void editor.flush().then((ok) => ok && router.push(queueQs ? `/?${queueQs}` : "/"));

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

  const setRev = async (r: number) => {
    if (!(await editor.flush())) return;
    const sp = new URLSearchParams(search);
    if (r === drafts.data?.[0]?.revision) sp.delete("rev");
    else sp.set("rev", String(r));
    const qs = sp.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  };

  const d = draft.data;
  const j = job.data;
  const editable = !!d && d.status === "draft" && j?.status === "in_review";
  const notEditable = () => {
    if (!d) return "There's no draft yet.";
    if (j?.status === "analyzing") return "A new revision is being generated.";
    if (d.status === "approved")
      return j?.status === "approved"
        ? `r${d.revision} is approved. Reopen it to make changes.`
        : `r${d.revision} is approved; it can't be changed.`;
    if (d.status === "superseded")
      return `r${d.revision} was replaced by a newer revision; switch to the newest to edit.`;
    return `The job is ${j?.status}.`;
  };

  const startTailor = () => {
    if (!j) return;
    if (j.status === "in_review")
      return toast("Already tailored. Regenerate makes a new revision, optionally with an instruction.");
    if (!TAILORABLE.includes(j.status)) return toast(`Can't tailor a job that is ${j.status}.`);
    tailor.mutate({ id: j.id }, { onSuccess: () => toast("Tailoring…", "ok") });
  };

  const openRegenerate = () => {
    if (!j) return;
    if (j.status === "analyzing") return toast("Already generating a revision.");
    if (j.status !== "in_review") {
      return toast(j.status === "approved" ? "This job is approved." : "Tailor this job first.");
    }
    setRegenOpen(true);
  };
  const regenerate = async (instructions: string, language: DraftLanguage) => {
    if (!j || !(await editor.flush())) return;
    regenFrom.current = drafts.data?.[0]?.revision ?? 0;
    tailor.mutate(
      { id: j.id, instructions: instructions || undefined, language },
      {
        onSuccess: () => {
          setRegenOpen(false);
          setEditing(false);
          setCompare(false);
          if (rev) void setRev(drafts.data?.[0]?.revision ?? 0);
          toast(`Generating r${(regenFrom.current ?? 0) + 1}…`, "ok");
        },
        onError: () => (regenFrom.current = null),
      },
    );
  };

  const toggleEdit = () => {
    if (!editing && !editable) return toast(notEditable());
    setTab("bullets");
    setCompare(false);
    if (editing) void editor.flush();
    setEditing(!editing);
  };
  // Entering edit mode puts the cursor in the summary.
  useEffect(() => {
    if (editing) document.querySelector<HTMLTextAreaElement>("[data-editor] textarea")?.focus();
  }, [editing]);

  const toggleCompare = () => {
    if (!compare && !prevSummary) return toast(d ? `r${d.revision} is the first revision.` : "No draft yet.");
    setTab("bullets");
    setEditing(false);
    setCompare(!compare);
  };

  const showTab = (t: Tab) => {
    if (t === "pdf") void editor.flush(); // the preview reads the saved content
    if (t !== "bullets") setEditing(false);
    setTab(t);
    if (t === "cover" && editable) setTimeout(() => coverRef.current?.focus(), 0);
  };

  const doApprove = async (confirmed = false) => {
    if (!d || approve.isPending) return;
    if (!editable) return toast(d.status === "approved" ? "Already approved. Download the PDF." : notEditable());
    if (!(await editor.flush())) return toast("Fix the save error before approving.", "error");
    const facts = qc.getQueryData<TailoredDraft>(keys.draft(d.id))?.checks.facts ?? d.checks.facts;
    if (facts.length > 0 && !confirmed) return setConfirmApprove(true);
    setConfirmApprove(false);
    setEditing(false);
    approve.reset();
    approve.mutate(d.id, {
      onSuccess: (a) => {
        setTab("pdf");
        toast(`Approved. ${a.pdf?.pages ?? "?"}-page PDF ready to download.`, "ok");
      },
    });
  };

  const canReopen = d?.status === "approved" && j?.status === "approved";
  const doReopen = () => {
    if (!d || reopen.isPending) return;
    reopen.mutate(d.id, {
      onSuccess: (n) => {
        setConfirmReopen(false);
        setCompare(false);
        setTab("bullets");
        void setRev(n.revision);
        toast(`r${n.revision} is open for editing. Approve it again for a new PDF.`, "ok");
      },
    });
  };

  const download = () => {
    if (!d) return;
    if (d.pdf) return window.location.assign(urls.draftPdf(d.id));
    const approved = drafts.data?.find((x) => x.status === "approved");
    if (approved) return toast(`r${approved.revision} is the approved revision; pick it in the revision list.`);
    toast("Approve the draft first to get the PDF.");
  };
  const downloadCoverLetter = () => {
    if (d) void editor.flush().then((ok) => ok && window.location.assign(urls.coverLetter(d.id, true)));
  };

  const onEscape = () => {
    const active = document.activeElement;
    if (isTextField(active)) return (active as HTMLElement).blur();
    if (editing) return toggleEdit();
    if (compare) return setCompare(false);
    backToQueue();
  };

  useHotkeys(
    [
      { keys: "[", description: "Previous job in the queue", group: "Review", handler: () => void go(-1) },
      { keys: "]", description: "Next job in the queue", group: "Review", handler: () => void go(1) },
      ...TABS.map((t) => ({
        keys: t.key!,
        description: `${t.label} tab`,
        group: "Review",
        handler: () => showTab(t.id),
      })),
      { keys: "i", description: "Edit the draft (Esc when done)", group: "Review", handler: toggleEdit },
      { keys: "e", description: "Show or hide all evidence", group: "Review", handler: toggleAll },
      { keys: "c", description: "Compare with the previous revision", group: "Review", handler: toggleCompare },
      { keys: "r", description: "Regenerate, with an optional instruction", group: "Review", handler: openRegenerate },
      {
        keys: "mod+enter",
        description: "Approve: render the PDF",
        group: "Review",
        handler: () => void doApprove(),
        allowInInputs: true,
      },
      { keys: "d", description: "Download the PDF", group: "Review", handler: download },
      { keys: "t", description: "Tailor (queued or failed job)", group: "Review", handler: startTailor },
      {
        keys: "escape",
        description: "Leave a field, edit mode or the diff; then back to the queue",
        group: "Review",
        handler: onEscape,
        allowInInputs: true,
      },
      { keys: "u", description: "Back to the queue", group: "Review", handler: backToQueue },
    ],
    [],
  );

  if (job.isError) {
    // 422: the id in the URL isn't a UUID, so no such job either.
    const missing = job.error instanceof ApiError && (job.error.status === 404 || job.error.status === 422);
    return (
      <StatePanel
        tone="danger"
        title={
          missing ? "Job not found." : isUnreachable(job.error) ? "The API isn't responding." : "Couldn't load the job."
        }
        actions={
          <>
            <Button size="sm" onClick={backToQueue}>
              Back to the queue <Kbd keys="escape" />
            </Button>
            {!missing && (
              <Button size="sm" onClick={() => job.refetch()} disabled={job.isFetching}>
                {job.isFetching ? "Retrying…" : "Retry"}
              </Button>
            )}
          </>
        }
      >
        {missing ? "It may have been deleted, or the link is wrong." : job.error.message}
      </StatePanel>
    );
  }
  if (!j) return <StatePanel loading title="Loading job…" />;

  const busy = j.status === "analyzing";

  const toolbar = (
    <Toolbar
      tabs={mobile ? PHONE_TABS : TABS}
      tab={tab}
      onTab={showTab}
      hasDraft={!!d}
      save={editor.state}
      editable={editable}
      editing={editing}
      compare={compare}
      hasPrev={!!prevSummary}
      approved={!!d?.pdf}
      approving={approve.isPending}
      onEdit={toggleEdit}
      onEvidence={toggleAll}
      onCompare={toggleCompare}
      onRegenerate={openRegenerate}
      onApprove={() => void doApprove()}
      onDownload={download}
      canReopen={canReopen}
      onReopen={() => setConfirmReopen(true)}
    />
  );

  const banners = (
    <>
      {approve.isError && (
        <div
          role="alert"
          className="flex items-start gap-2 border-b border-border bg-bg-subtle px-4 py-1.5 text-xs text-danger"
          data-testid="approve-error"
        >
          <span className="min-w-0 flex-1">
            <span className="block font-medium">Approve failed: {approve.error.message}</span>
            <span className="block text-fg-muted">
              Nothing was locked and your edits are saved. Fix the draft, then approve again.
            </span>
          </span>
          <button type="button" className="text-fg-muted hover:text-fg" onClick={() => approve.reset()}>
            Dismiss
          </button>
        </div>
      )}
      {d && cv.isError && (
        <p role="alert" className="border-b border-border bg-bg-subtle px-4 py-1.5 text-xs text-warn">
          Couldn&apos;t load the CV version this draft was made from ({cv.error.message}), so evidence isn&apos;t shown
          and citations can&apos;t be edited.
        </p>
      )}
      {d && d.job_changed && editable && !busy && (
        <div
          role="status"
          className="flex items-center gap-2 border-b border-border bg-bg-subtle px-4 py-1.5 text-xs text-warn"
          data-testid="job-changed"
        >
          <span className="min-w-0 flex-1">
            The job was edited after r{d.revision} was tailored. Regenerate to tailor the draft to the new version.
          </span>
          <Button size="sm" variant="ghost" onClick={openRegenerate}>
            Regenerate <Kbd keys="r" />
          </Button>
        </div>
      )}
      {d && busy && (
        <p className="apta-scan border-b border-border bg-bg-subtle px-4 py-1.5 text-xs text-fg-muted" role="status">
          <Spinner className="mr-2" />
          Generating a new revision… it opens here, with a diff, when it&apos;s ready.
        </p>
      )}
    </>
  );

  const jobLocked =
    j.status === "analyzing"
      ? "A revision is being generated; edit the job when it's done."
      : j.status === "approved"
        ? "The job is approved. Reopen the approved draft to edit the job."
        : undefined;
  const jobPane = (
    <JobDescription
      job={j}
      matched={d?.matched_keywords ?? []}
      missing={d?.missing_keywords ?? []}
      hasDraft={!!d}
      locked={jobLocked}
    />
  );

  const draftPane =
    drafts.isError || draft.isError ? (
      <StatePanel
        tone="danger"
        title="Couldn't load the draft."
        actions={
          <Button
            size="sm"
            onClick={() => void (drafts.isError ? drafts.refetch() : draft.refetch())}
            disabled={drafts.isFetching || draft.isFetching}
          >
            Retry
          </Button>
        }
      >
        {(drafts.error ?? draft.error)?.message}
      </StatePanel>
    ) : !d ? (
      <EmptyDraft
        job={j}
        loading={drafts.isPending || (!!summary && draft.isPending)}
        onTailor={startTailor}
        tailoring={tailor.isPending}
      />
    ) : tab === "cover" ? (
      <CoverLetterTab
        ref={coverRef}
        text={working?.cover_letter ?? d.content.cover_letter}
        editable={editable}
        onChange={(cover_letter) => editor.update((c) => ({ ...c, cover_letter }))}
        onDownload={downloadCoverLetter}
      />
    ) : tab === "pdf" ? (
      <PdfTab draft={d} />
    ) : compare ? (
      prevDraft.data ? (
        <DiffView
          before={prevDraft.data.content}
          after={working ?? d.content}
          beforeRev={prevDraft.data.revision}
          afterRev={d.revision}
          instructions={d.generation_meta.instructions as string | null | undefined}
          cv={cv.data?.data}
        />
      ) : (
        <p className="p-4 text-fg-muted">Loading r{prevSummary?.revision}…</p>
      )
    ) : editing && editor.content ? (
      <DraftEditor content={editor.content} cv={cv.data?.data} onChange={editor.update} />
    ) : (
      <DraftPane draft={d} content={working} cv={cv.data?.data} expanded={expanded} onToggle={toggle} />
    );

  return (
    <div className="flex h-full flex-col">
      <Header
        job={j}
        draft={d}
        revisions={drafts.data ?? []}
        onRev={(r) => void setRev(r)}
        position={pos >= 0 ? `${pos + 1} / ${items.length}` : undefined}
        onBack={backToQueue}
        onPrev={() => go(-1)}
        onNext={() => go(1)}
      />
      {j.status === "approved" && (
        <ApplicationBar job={j} approvedRevision={drafts.data?.find((x) => x.status === "approved")?.revision} />
      )}
      {d && (d.checks.facts.length > 0 || d.checks.style.length > 0) && <Checks draft={d} />}
      {mobile ? (
        // A phone: the job and the draft are tabs of one pane.
        <section aria-label="Job and draft" className="flex min-h-0 flex-1 flex-col" data-pane="tabs">
          {toolbar}
          {banners}
          <div className="min-h-0 flex-1 overflow-auto" data-scroll="draft">
            {tab === "job" ? <div data-pane="job">{jobPane}</div> : draftPane}
          </div>
        </section>
      ) : (
        <div className="grid min-h-0 flex-1 grid-cols-2 divide-x divide-border">
          <section aria-label="Job description" className="min-h-0 overflow-auto" data-pane="job">
            {jobPane}
          </section>
          <section aria-label="Tailored draft" className="flex min-h-0 flex-col" data-pane="draft">
            {d && toolbar}
            {banners}
            <div className="min-h-0 flex-1 overflow-auto" data-scroll="draft">
              {draftPane}
            </div>
          </section>
        </div>
      )}
      <footer className="flex h-7 items-center gap-4 border-t border-border px-4 text-xs text-fg-muted max-sm:hidden">
        <span className="flex items-center gap-1">
          <Kbd keys="[" />
          <Kbd keys="]" /> prev/next job
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="i" /> edit
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="c" /> compare
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="r" /> regenerate
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="mod+enter" /> approve
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="d" /> download
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="escape" /> back
        </span>
        <span className="ml-auto flex items-center gap-1">
          <Kbd keys="?" /> all shortcuts
        </span>
      </footer>
      <RegenerateDialog
        key={regenOpen ? "open" : "closed"}
        open={regenOpen}
        nextRevision={(drafts.data?.[0]?.revision ?? 0) + 1}
        language={draftLanguage(d?.generation_meta)}
        pending={tailor.isPending}
        onClose={() => setRegenOpen(false)}
        onSubmit={(text, language) => void regenerate(text, language)}
      />
      <Dialog open={confirmReopen} onClose={() => setConfirmReopen(false)} title={`Reopen r${d?.revision ?? ""} to edit?`}>
        <p className="mb-2 text-xs text-fg-muted">
          This makes r{(drafts.data?.[0]?.revision ?? 0) + 1}, an editable copy of the approved revision, and moves the
          job back to In review. You can then edit the draft or the job, and approve again for a new PDF.
        </p>
        <p className="mb-3 text-xs text-fg-muted">
          r{d?.revision} and its PDF stay on record. A recorded application keeps the PDF that was sent until you choose the new one.
        </p>
        {reopen.isError && (
          <p role="alert" className="mb-3 text-xs text-danger">
            {reopen.error.message}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button onClick={() => setConfirmReopen(false)}>Cancel</Button>
          <Button variant="primary" data-autofocus disabled={reopen.isPending} onClick={doReopen}>
            {reopen.isPending ? "Reopening…" : "Reopen"}
          </Button>
        </div>
      </Dialog>
      <Dialog open={confirmApprove} onClose={() => setConfirmApprove(false)} title="Approve with fact warnings?">
        <ul className="mb-3 grid gap-1 text-xs text-danger">
          {d?.checks.facts.map((f, i) => (
            <li key={i}>{f}</li>
          ))}
        </ul>
        <p className="mb-3 text-xs text-fg-muted">Approving locks this revision and renders the PDF.</p>
        <div className="flex justify-end gap-2">
          <Button onClick={() => setConfirmApprove(false)}>Keep editing</Button>
          <Button variant="primary" data-autofocus onClick={() => void doApprove(true)}>
            Approve anyway
          </Button>
        </div>
      </Dialog>
    </div>
  );
}

const SAVE_LABEL: Record<SaveState["kind"], string> = {
  saved: "Saved",
  dirty: "Unsaved…",
  saving: "Saving…",
  error: "Not saved",
};

function Toolbar(p: {
  tabs: typeof TABS;
  tab: Tab;
  onTab: (t: Tab) => void;
  hasDraft: boolean;
  save: SaveState;
  editable: boolean;
  editing: boolean;
  compare: boolean;
  hasPrev: boolean;
  approved: boolean;
  approving: boolean;
  onEdit: () => void;
  onEvidence: () => void;
  onCompare: () => void;
  onRegenerate: () => void;
  onApprove: () => void;
  onDownload: () => void;
  canReopen: boolean;
  onReopen: () => void;
}) {
  const noFocus = (e: React.MouseEvent) => e.preventDefault(); // keep shortcuts working after a click
  const saveLabel = (p.editable || p.save.kind !== "saved") && p.hasDraft ? SAVE_LABEL[p.save.kind] : "";
  return (
    <div className="flex flex-wrap items-center gap-1 border-b border-border px-2 py-1" role="toolbar">
      <div role="tablist" className="flex gap-0.5 max-sm:w-full">
        {p.tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={p.tab === t.id}
            onMouseDown={noFocus}
            onClick={() => p.onTab(t.id)}
            className={cn(
              "rounded px-2 py-0.5 text-xs max-sm:flex-1",
              p.tab === t.id ? "bg-bg-subtle font-medium text-fg" : "text-fg-muted hover:text-fg",
            )}
          >
            {t.label} {t.key && <span className="text-fg-muted max-sm:hidden">{t.key}</span>}
          </button>
        ))}
      </div>
      <span
        className={cn("ml-auto text-xs max-sm:ml-0", p.save.kind === "error" ? "text-danger" : "text-fg-muted")}
        title={p.save.kind === "error" ? p.save.message : undefined}
        data-testid="save-state"
      >
        {saveLabel}
        {p.save.kind === "error" && `: ${p.save.message}`}
      </span>
      {p.hasDraft && p.tab === "bullets" && !p.editing && !p.compare && (
        <Button
          size="sm"
          variant="ghost"
          onMouseDown={noFocus}
          onClick={p.onEvidence}
          title="Show or hide all evidence"
        >
          Evidence <Kbd keys="e" />
        </Button>
      )}
      {p.hasPrev && (
        <Button size="sm" variant={p.compare ? "default" : "ghost"} onMouseDown={noFocus} onClick={p.onCompare}>
          Compare <Kbd keys="c" />
        </Button>
      )}
      {p.editable && (
        <>
          <Button size="sm" variant={p.editing ? "default" : "ghost"} onMouseDown={noFocus} onClick={p.onEdit}>
            {p.editing ? "Done" : "Edit"} <Kbd keys={p.editing ? "escape" : "i"} />
          </Button>
          <Button size="sm" variant="ghost" onMouseDown={noFocus} onClick={p.onRegenerate}>
            Regenerate <Kbd keys="r" />
          </Button>
          <Button size="sm" variant="primary" disabled={p.approving} onMouseDown={noFocus} onClick={p.onApprove}>
            {p.approving ? "Rendering PDF…" : "Approve"} <Kbd keys="mod+enter" inverse />
          </Button>
        </>
      )}
      {p.canReopen && (
        <Button
          size="sm"
          variant="ghost"
          onMouseDown={noFocus}
          onClick={p.onReopen}
          title="Make an editable copy of the approved revision"
        >
          Reopen to edit
        </Button>
      )}
      {p.approved && (
        <Button size="sm" variant="primary" onMouseDown={noFocus} onClick={p.onDownload}>
          Download PDF <Kbd keys="d" inverse />
        </Button>
      )}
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
  onPrev,
  onNext,
}: {
  job: Job;
  draft: TailoredDraft | undefined;
  revisions: DraftSummary[];
  onRev: (r: number) => void;
  position?: string;
  onBack: () => void;
  onPrev: () => void;
  onNext: () => void;
}) {
  const step = "rounded px-1 text-fg-muted hover:bg-bg-subtle hover:text-fg";
  return (
    <div className="border-b border-border px-4 py-2 max-sm:py-1">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <button type="button" onClick={onBack} className="text-fg-muted hover:text-fg" title="Back to the queue (Esc)">
          ← Queue
        </button>
        {position && (
          <span className="flex items-center gap-1 text-xs text-fg-muted tabular-nums">
            <button type="button" onClick={onPrev} className={step} title="Previous job in the queue ([)">
              ‹ <span className="sr-only">Previous job</span>
            </button>
            {position}
            <button type="button" onClick={onNext} className={step} title="Next job in the queue (])">
              › <span className="sr-only">Next job</span>
            </button>
          </span>
        )}
        <h1
          className="min-w-0 truncate text-sm font-semibold max-sm:order-last max-sm:w-full max-sm:whitespace-normal"
          title={job.title}
        >
          {job.title}
          <span className="ml-2 font-normal text-fg-muted">
            {job.company}
            {job.location ? ` · ${job.location}` : ""}
          </span>
        </h1>
        <StatusBadge status={job.status} />
        {draft && (
          <span className="ml-auto flex shrink-0 flex-wrap items-center gap-x-3 text-xs text-fg-muted">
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
            <span title={`prompt ${draft.prompt_version}`} className="max-sm:hidden">
              {draft.model}
            </span>
          </span>
        )}
      </div>
      <JobOrigin job={job} />
      {job.status === "failed" && job.error && (
        <p className="mt-1 text-xs text-danger">Tailoring failed: {job.error}</p>
      )}
      {draft && draft.content.added_keywords.length > 0 && (
        <div className="mt-1.5 flex flex-wrap items-center gap-1 text-xs" data-testid="added-keywords">
          <span
            className="mr-1 cursor-help text-fg-muted underline decoration-dotted underline-offset-2"
            title="Terms from the posting that your CV doesn't name but its highlights show. Check each one before approving."
          >
            Added from your experience:
          </span>
          {draft.content.added_keywords.map((a) => (
            <span
              key={a.keyword}
              title={`${a.reason} (cites ${a.source_ids.join(", ")})`}
              className="cursor-help rounded border border-accent/40 px-1.5 text-fg"
            >
              {a.keyword}
            </span>
          ))}
        </div>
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

function EmptyDraft({
  job,
  loading,
  onTailor,
  tailoring,
}: {
  job: Job;
  loading: boolean;
  onTailor: () => void;
  tailoring: boolean;
}) {
  if (loading) return <StatePanel loading title="Loading draft…" />;
  const text: Record<string, string> = {
    analyzing: "Tailoring… this updates by itself.",
    queued: "Not tailored yet.",
    failed: "Tailoring failed (see above).",
  };
  return (
    <StatePanel
      loading={job.status === "analyzing"}
      title={text[job.status] ?? "This job has no draft."}
      actions={
        TAILORABLE.includes(job.status) && (
          <Button size="sm" variant="primary" onClick={onTailor} disabled={tailoring}>
            {job.status === "failed" ? "Try again" : "Tailor"} <Kbd keys="t" inverse />
          </Button>
        )
      }
    >
      {job.status === "queued" && "Tailoring takes several seconds and uses one Groq call."}
    </StatePanel>
  );
}

/** Where the job came from: source, remote scope, the original posting, and the pre-filter score. */
function JobOrigin({ job }: { job: Job }) {
  const remote = remoteLabel(job.remote_scope);
  const via = typeof job.ingest_meta?.via === "string" ? job.ingest_meta.via : null;
  return (
    <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-fg-muted" data-testid="job-origin">
      <span>
        {sourceLabel(job.source)}
        {via ? ` (via ${sourceLabel(via)})` : ""}
      </span>
      {remote && <span>{remote}</span>}
      {job.posted_at && <span>Posted {job.posted_at.slice(0, 10)}</span>}
      {job.prefilter_score != null && (
        <span title={scoreReasons(job)} className="cursor-help underline decoration-dotted underline-offset-2">
          Pre-filter {job.prefilter_score}
        </span>
      )}
      {job.source_url && (
        <a
          href={job.source_url}
          target="_blank"
          rel="noopener noreferrer"
          className="touch inline-flex items-center text-accent hover:underline"
        >
          Original posting ↗
        </a>
      )}
    </div>
  );
}
