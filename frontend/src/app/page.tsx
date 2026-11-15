"use client";

// The job queue. Day 11: live data from GET /jobs. Day 12 adds j/k selection,
// filters, sorting and the row actions.
import { JobTable } from "@/components/queue/JobTable";
import { Button, Kbd } from "@/components/ui";
import { useHotkeys } from "@/lib/hotkeys";
import { useJobs } from "@/lib/queries";

export default function QueuePage() {
  const jobs = useJobs({ sort: "fetched_on", order: "desc" });

  useHotkeys([{ keys: "r", description: "Refresh", group: "Queue", handler: () => void jobs.refetch() }]);

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-9 items-center gap-3 border-b border-border px-4">
        <h1 className="text-sm font-semibold">Queue</h1>
        {jobs.data && (
          <span className="text-fg-muted">
            {jobs.data.items.length < jobs.data.total
              ? `${jobs.data.items.length} of ${jobs.data.total}`
              : `${jobs.data.total} ${jobs.data.total === 1 ? "job" : "jobs"}`}
          </span>
        )}
        <Button size="sm" variant="ghost" className="ml-auto" onClick={() => jobs.refetch()} disabled={jobs.isFetching}>
          {jobs.isFetching ? "Refreshing…" : "Refresh"} <Kbd keys="r" />
        </Button>
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
        {jobs.isPending ? (
          <p className="p-4 text-fg-muted">Loading…</p>
        ) : jobs.isError ? (
          <p role="alert" className="p-4 text-danger">
            Couldn&apos;t load jobs: {jobs.error.message}
          </p>
        ) : jobs.data.items.length === 0 ? (
          <p className="p-4 text-fg-muted">No jobs yet.</p>
        ) : (
          <JobTable jobs={jobs.data.items} />
        )}
      </div>
    </div>
  );
}
