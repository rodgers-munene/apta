"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Button, Kbd, StatePanel, useToast } from "@/components/ui";
import { isUnreachable } from "@/lib/api";
import { useHotkeys } from "@/lib/hotkeys";
import { REJECTABLE, TAILORABLE, useActiveCv, useJobs, useOnboarding, useSetJobStatus, useTailor } from "@/lib/queries";
import type { JobListItem, JobSort } from "@/lib/types";

import { SKIP_KEY } from "@/components/welcome/WelcomeView";

import { JobTable } from "./JobTable";
import { NewJobDialog } from "./NewJobDialog";
import { QueueFilters } from "./QueueFilters";
import { DEFAULT_ORDER, isFiltered, NO_FILTERS, useQueueParams } from "./useQueueParams";

/**
 * The job queue: filter, sort and triage with the keyboard.
 * j/k select, Enter opens, t tailors, x rejects (or restores), n adds a job.
 */
export function QueueView() {
  const router = useRouter();
  const toast = useToast();
  const { params, api, update } = useQueueParams();
  const jobs = useJobs(api);
  const setStatus = useSetJobStatus();
  const tailor = useTailor();
  const search = useRef<HTMLInputElement>(null);
  const [adding, setAdding] = useState(false);

  // A new user with no CV and no search yet starts with the welcome wizard (unless they skipped it).
  const [skipped] = useState(() => typeof window !== "undefined" && !!window.localStorage.getItem(SKIP_KEY));
  const onboarding = useOnboarding({ enabled: !skipped });
  useEffect(() => {
    if (!skipped && onboarding.data?.needed) router.replace("/welcome");
  }, [skipped, onboarding.data?.needed, router]);

  // Selection follows the job's id across refetches. If the job leaves the list
  // (e.g. rejected while filtering it out), the row now at its position is selected.
  const [selected, setSelected] = useState<{ id: string | null; index: number }>({ id: null, index: 0 });
  const items = jobs.data?.items ?? [];
  let index = items.findIndex((j) => j.id === selected.id);
  if (index < 0) index = Math.min(selected.index, items.length - 1);
  const current: JobListItem | undefined = items[index];

  const select = (i: number) => {
    const j = items[Math.max(0, Math.min(i, items.length - 1))];
    if (j) setSelected({ id: j.id, index: items.indexOf(j) });
  };
  const selectId = (id: string) =>
    setSelected({
      id,
      index: Math.max(
        0,
        items.findIndex((j) => j.id === id),
      ),
    });
  const open = (id: string) => router.push(`/jobs/${id}`);

  const tailorCurrent = () => {
    if (!current) return;
    if (current.status === "in_review") {
      toast("Already tailored. Open it (Enter) to review or regenerate.");
      return;
    }
    if (!TAILORABLE.includes(current.status)) {
      toast(`Can't tailor a job that is ${current.status.replace("_", " ")}.`);
      return;
    }
    const { id, title } = current;
    tailor.mutate({ id }, { onSuccess: () => toast(`Tailoring: ${title}`, "ok") });
  };

  const rejectCurrent = () => {
    if (!current) return;
    const { id, title, status } = current;
    if (status === "rejected") {
      setStatus.mutate({ id, status: "queued" }, { onSuccess: () => toast(`Restored to queue: ${title}`) });
    } else if (REJECTABLE.includes(status)) {
      setStatus.mutate(
        { id, status: "rejected" },
        { onSuccess: () => toast(`Rejected: ${title}. Press x again to restore.`) },
      );
    } else {
      toast(`Can't reject a job that is ${status.replace("_", " ")}.`);
    }
  };

  const sortBy = (sort: JobSort) =>
    update({ sort, order: sort === params.sort ? (params.order === "asc" ? "desc" : "asc") : DEFAULT_ORDER[sort] });

  useHotkeys(
    [
      { keys: ["j", "arrowdown"], description: "Next job", group: "Queue", handler: () => select(index + 1) },
      { keys: ["k", "arrowup"], description: "Previous job", group: "Queue", handler: () => select(index - 1) },
      { keys: "enter", description: "Open job", group: "Queue", handler: () => current && open(current.id) },
      { keys: "t", description: "Tailor job", group: "Queue", handler: tailorCurrent },
      { keys: "x", description: "Reject job (again to restore)", group: "Queue", handler: rejectCurrent },
      { keys: "n", description: "New job", group: "Queue", handler: () => setAdding(true) },
      { keys: "/", description: "Search", group: "Queue", handler: () => search.current?.focus() },
      { keys: "r", description: "Refresh", group: "Queue", handler: () => void jobs.refetch() },
    ],
    [],
  );

  const data = jobs.data;
  const filtered = isFiltered(params);

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-9 items-center gap-3 border-b border-border px-4">
        <h1 className="text-sm font-semibold">Queue</h1>
        {data && (
          <span key={data.total} className="apta-tick font-mono text-xs text-fg-muted tabular-nums" aria-live="polite">
            {data.items.length < data.total
              ? `${data.items.length} of ${data.total}`
              : `${data.total} ${data.total === 1 ? "job" : "jobs"}`}
          </span>
        )}
        <div className="ml-auto flex items-center gap-1">
          <Button size="sm" variant="ghost" onClick={() => jobs.refetch()} disabled={jobs.isFetching}>
            {jobs.isFetching ? "Refreshing…" : "Refresh"} <Kbd keys="r" />
          </Button>
          <Button size="sm" onClick={() => setAdding(true)}>
            New job <Kbd keys="n" />
          </Button>
        </div>
      </div>
      <QueueFilters ref={search} params={params} update={update} />
      <NoCvBanner />
      <div className="min-h-0 flex-1 overflow-auto">
        {jobs.isPending ? (
          <StatePanel loading title="Loading jobs…" />
        ) : jobs.isError ? (
          <StatePanel
            tone="danger"
            title={isUnreachable(jobs.error) ? "The API isn't responding." : "Couldn't load jobs."}
            actions={
              <Button size="sm" onClick={() => jobs.refetch()} disabled={jobs.isFetching}>
                {jobs.isFetching ? "Retrying…" : "Retry"} <Kbd keys="r" />
              </Button>
            }
          >
            {jobs.error.message}
          </StatePanel>
        ) : items.length === 0 ? (
          filtered ? (
            <StatePanel
              title="No jobs match these filters."
              actions={
                <Button size="sm" onClick={() => update(NO_FILTERS)}>
                  Clear filters
                </Button>
              }
            />
          ) : (
            <StatePanel
              title="No jobs yet."
              actions={
                <>
                  <Button size="sm" variant="primary" onClick={() => setAdding(true)}>
                    New job <Kbd keys="n" inverse />
                  </Button>
                  <Button size="sm" onClick={() => router.push("/welcome")}>
                    Set up your search
                  </Button>
                </>
              }
            >
              Paste a posting with <Kbd keys="n" />, or set up your search and let Apta find jobs for you.
            </StatePanel>
          )
        ) : (
          <JobTable
            jobs={items}
            selectedId={current?.id ?? null}
            onSelect={selectId}
            onOpen={open}
            sort={params.sort}
            order={params.order}
            onSort={sortBy}
          />
        )}
      </div>
      <footer className="flex h-7 items-center gap-4 border-t border-border px-4 text-xs text-fg-muted">
        <span className="flex items-center gap-1">
          <Kbd keys="j" />
          <Kbd keys="k" /> move
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="enter" /> open
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="t" /> tailor
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="x" /> reject
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="n" /> new
        </span>
        <span className="ml-auto flex items-center gap-1">
          <Kbd keys="?" /> all shortcuts
        </span>
      </footer>
      <NewJobDialog open={adding} onClose={() => setAdding(false)} onCreated={selectId} />
    </div>
  );
}

/** Tailoring needs an active master CV; say so before a tailor fails. */
function NoCvBanner() {
  const cv = useActiveCv();
  if (cv.data !== null) return null;
  return (
    <p role="alert" className="border-b border-border bg-bg-subtle px-4 py-1.5 text-xs text-warn" data-testid="no-cv">
      No active master CV, so tailoring will fail. Load one with{" "}
      <code>docker compose exec api python -m scripts.seed_cv</code> (or <code>POST /cv</code>).
    </p>
  );
}
