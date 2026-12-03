"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Button, Kbd, pageCount, Pager, rangeLabel, StatePanel, useToast } from "@/components/ui";
import { isUnreachable } from "@/lib/api";
import { useHotkeys } from "@/lib/hotkeys";
import { useIsMobile } from "@/lib/useIsMobile";
import { REJECTABLE, TAILORABLE, useActiveCv, useJobs, useOnboarding, useSetJobStatus, useTailor } from "@/lib/queries";
import type { JobListItem, JobSort } from "@/lib/types";

import { SKIP_KEY } from "@/components/welcome/WelcomeView";

import { JobCards } from "./JobCards";
import { JobTable } from "./JobTable";
import { NewJobDialog } from "./NewJobDialog";
import { QueueFilters } from "./QueueFilters";
import { DEFAULT_ORDER, isFiltered, NO_FILTERS, useQueueParams } from "./useQueueParams";

/**
 * The job queue: filter, sort and triage with the keyboard.
 * j/k select, Enter opens, t tailors, x rejects (or restores), n adds a job, [ and ] change page.
 * Each of those also has a button; on a phone the table becomes a list of cards.
 * PAGE_SIZE jobs a page; the page is in the URL with the filters.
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
  const mobile = useIsMobile();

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

  // A new page starts at its top, with its first job selected.
  const list = useRef<HTMLDivElement>(null);
  const goToPage = (page: number) => {
    const last = pageCount(jobs.data?.total ?? 0);
    const to = Math.max(1, Math.min(page, last));
    if (to === params.page) return;
    setSelected({ id: null, index: 0 });
    list.current?.scrollTo({ top: 0 });
    update({ page: to });
  };
  // Past the last page (the last jobs on it were rejected, or a bookmarked page): go to the last one.
  const total = jobs.data?.total;
  useEffect(() => {
    if (total !== undefined && params.page > pageCount(total) && !jobs.isPlaceholderData)
      update({ page: pageCount(total) });
  }, [total, params.page, jobs.isPlaceholderData, update]);

  const tailorJob = (job: JobListItem | undefined = current) => {
    if (!job) return;
    if (job.status === "in_review") {
      toast("Already tailored. Open it to review or regenerate.");
      return;
    }
    if (!TAILORABLE.includes(job.status)) {
      toast(`Can't tailor a job that is ${job.status.replace("_", " ")}.`);
      return;
    }
    const { id, title } = job;
    tailor.mutate({ id }, { onSuccess: () => toast(`Tailoring: ${title}`, "ok") });
  };

  const rejectJob = (job: JobListItem | undefined = current) => {
    if (!job) return;
    const { id, title, status } = job;
    if (status === "rejected") {
      setStatus.mutate({ id, status: "queued" }, { onSuccess: () => toast(`Restored to queue: ${title}`) });
    } else if (REJECTABLE.includes(status)) {
      setStatus.mutate(
        { id, status: "rejected" },
        { onSuccess: () => toast(`Rejected: ${title}. Restore it from the same button.`) },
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
      { keys: "t", description: "Tailor job", group: "Queue", handler: () => tailorJob() },
      { keys: "x", description: "Reject job (again to restore)", group: "Queue", handler: () => rejectJob() },
      { keys: "n", description: "New job", group: "Queue", handler: () => setAdding(true) },
      { keys: "/", description: "Search", group: "Queue", handler: () => search.current?.focus() },
      { keys: "r", description: "Refresh", group: "Queue", handler: () => void jobs.refetch() },
      { keys: "[", description: "Previous page", group: "Queue", handler: () => goToPage(params.page - 1) },
      { keys: "]", description: "Next page", group: "Queue", handler: () => goToPage(params.page + 1) },
    ],
    [],
  );

  const data = jobs.data;
  const filtered = isFiltered(params);

  return (
    <div className="flex h-full flex-col">
      <div className="flex min-h-9 flex-wrap items-center gap-x-3 gap-y-1 border-b border-border px-4 max-sm:py-1">
        <h1 className="text-sm font-semibold">Queue</h1>
        {data && (
          <span key={data.total} className="apta-tick font-mono text-xs text-fg-muted tabular-nums" aria-live="polite">
            {rangeLabel(params.page, data.items.length, data.total, ["job", "jobs"])}
          </span>
        )}
        <div className="ml-auto flex items-center gap-1">
          {/* The selected row's shortcuts as buttons (on a phone each card has its own). */}
          {!mobile && current && (
            <span className="mr-2 flex items-center gap-1" role="group" aria-label="Selected job">
              <Button size="sm" variant="ghost" onClick={() => open(current.id)}>
                Open <Kbd keys="enter" />
              </Button>
              {TAILORABLE.includes(current.status) && (
                <Button size="sm" variant="ghost" onClick={() => tailorJob()} disabled={tailor.isPending}>
                  Tailor <Kbd keys="t" />
                </Button>
              )}
              {(current.status === "rejected" || REJECTABLE.includes(current.status)) && (
                <Button size="sm" variant="ghost" onClick={() => rejectJob()} disabled={setStatus.isPending}>
                  {current.status === "rejected" ? "Restore" : "Reject"} <Kbd keys="x" />
                </Button>
              )}
            </span>
          )}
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
      <div ref={list} className="min-h-0 flex-1 overflow-auto">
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
        ) : items.length === 0 && params.page > 1 ? (
          <StatePanel loading title="Loading jobs…" />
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
              Paste a posting with New job, or set up your search and let Apta find jobs for you.
            </StatePanel>
          )
        ) : mobile ? (
          <JobCards
            jobs={items}
            onOpen={open}
            onTailor={tailorJob}
            onReject={rejectJob}
            busy={tailor.isPending || setStatus.isPending}
          />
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
      {data && <Pager page={params.page} total={data.total} onPage={goToPage} busy={jobs.isPlaceholderData} />}
      <footer className="flex h-7 items-center gap-4 border-t border-border px-4 text-xs text-fg-muted max-sm:hidden">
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
        <span className="flex items-center gap-1">
          <Kbd keys="[" />
          <Kbd keys="]" /> page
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
      No active master CV, so tailoring will fail.{" "}
      <Link href="/settings#cv" className="underline">
        Upload your CV in Settings
      </Link>
      .
    </p>
  );
}
