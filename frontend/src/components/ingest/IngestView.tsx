"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useRef } from "react";

import { Button, cn, Spinner, StatePanel, Table, TBody, Td, Th, THead, Tr, useToast } from "@/components/ui";
import { isUnreachable } from "@/lib/api";
import { postedLabel, scoreReasons, sourceLabel } from "@/lib/jobLabels";
import { keys, useIngestNow, useIngestRuns, useIngestSources, useJobs, useSetJobStatus } from "@/lib/queries";
import type { components } from "@/lib/types";

type Run = components["schemas"]["IngestRunRead"];

const time = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

/**
 * Ingestion at a glance: the last run per source, "Ingest now", and the jobs the
 * pre-filter rejected in the last 24 hours, to check it isn't dropping good ones.
 */
export function IngestView() {
  const qc = useQueryClient();
  const sources = useIngestSources();
  const runs = useIngestRuns();
  const ingest = useIngestNow();

  const latest = new Map<string, Run>();
  for (const r of runs.data ?? []) if (!latest.has(r.source)) latest.set(r.source, r);
  const running = (runs.data ?? []).some((r) => !r.finished_at);

  // When runs finish, the queue and the rejected list below have new jobs.
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && !running) void qc.invalidateQueries({ queryKey: keys.jobs });
    wasRunning.current = running;
  }, [running, qc]);

  const scheduled = (sources.data ?? []).filter((s) => s.scheduled);
  // Scheduled sources first, then any that have run, then the rest.
  const rows = [...(sources.data ?? [])].sort(
    (a, b) =>
      Number(b.scheduled) - Number(a.scheduled) ||
      Number(latest.has(b.name)) - Number(latest.has(a.name)) ||
      a.name.localeCompare(b.name),
  );

  return (
    <div className="flex h-full flex-col overflow-auto">
      <div className="flex min-h-9 shrink-0 flex-wrap items-center gap-x-3 border-b border-border px-4 max-sm:py-1">
        <h1 className="text-sm font-semibold">Ingestion</h1>
        <span className="text-fg-muted">
          {scheduled.length
            ? `${scheduled.length} scheduled: ${scheduled.map((s) => s.name).join(", ")}`
            : "No sources scheduled (turn some on in Settings)"}
        </span>
        <div className="ml-auto flex items-center gap-2">
          {ingest.isError && <span className="text-xs text-danger">{ingest.error.message}</span>}
          <Button
            size="sm"
            variant="primary"
            disabled={!scheduled.length || running || ingest.isPending}
            onClick={() => ingest.mutate(undefined)}
            title={scheduled.length ? "Run every scheduled source now" : "No sources scheduled"}
          >
            {running && <Spinner className="text-white" />}
            {running ? "Running…" : "Ingest now"}
          </Button>
        </div>
      </div>

      <section aria-labelledby="runs-heading" className="border-b border-border">
        <h2 id="runs-heading" className="px-4 pt-3 pb-1 text-xs font-semibold text-fg-muted uppercase">
          Last run per source
        </h2>
        {sources.isPending || runs.isPending ? (
          <StatePanel loading title="Loading runs…" />
        ) : sources.isError || runs.isError ? (
          <StatePanel tone="danger" title="Couldn't load ingestion runs.">
            {isUnreachable(sources.error ?? runs.error)
              ? "The API isn't responding."
              : (sources.error ?? runs.error)?.message}
          </StatePanel>
        ) : (
          <Table>
            <THead>
              <tr>
                <Th className="w-full">Source</Th>
                <Th>Last run</Th>
                <Th className="text-right" title="Postings the source returned">
                  Fetched
                </Th>
                <Th className="text-right" title="Stored as queued">
                  New
                </Th>
                <Th className="text-right max-sm:hidden" title="Stored as rejected by the pre-filter">
                  Rejected
                </Th>
                <Th className="text-right max-sm:hidden" title="Already in Apta">
                  Dup.
                </Th>
                <Th
                  className="text-right max-sm:hidden"
                  title="Dropped before storing: too old, title keywords, not open to Kenya"
                >
                  Dropped
                </Th>
                <Th className="text-right max-sm:hidden">Errors</Th>
                <Th />
              </tr>
            </THead>
            <TBody>
              {rows.map((s) => {
                const r = latest.get(s.name);
                return (
                  <Tr key={s.name} data-source={s.name}>
                    <Td className={cn("max-w-0", r && !r.finished_at && "apta-scan text-accent")} title={s.description}>
                      <div className="truncate">
                        {sourceLabel(s.name)}
                        {s.scheduled && <span className="ml-2 text-xs text-fg-muted">scheduled</span>}
                      </div>
                      {r?.error && (
                        <div className="truncate text-xs text-danger" title={r.error}>
                          {r.error}
                        </div>
                      )}
                    </Td>
                    <Td className="font-mono text-xs whitespace-nowrap text-fg-muted">
                      {r && !r.finished_at && <Spinner className="mr-1.5" />}
                      {!r ? "never" : !r.finished_at ? "running…" : `${time(r.started_at)} · ${r.trigger}`}
                    </Td>
                    <Num v={r?.fetched} />
                    <Num v={r?.new} />
                    {/* A phone shows what came in; the breakdown needs a wider screen. */}
                    <Num v={r?.rejected} wide />
                    <Num v={r?.duplicate} wide />
                    <Num v={r?.filtered} wide />
                    <Num v={r?.errors} bad={!!r && (!r.ok || r.errors > 0)} wide />
                    <Td>
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={running || ingest.isPending || s.name === "sample"}
                        onClick={() => ingest.mutate([s.name])}
                      >
                        Run
                      </Button>
                    </Td>
                  </Tr>
                );
              })}
            </TBody>
          </Table>
        )}
      </section>

      <RejectedToday />
    </div>
  );
}

function Num({ v, bad, wide }: { v?: number; bad?: boolean; wide?: boolean }) {
  return (
    <Td
      className={cn(
        "text-right font-mono text-xs tabular-nums",
        bad ? "text-danger" : "text-fg-muted",
        wide && "max-sm:hidden",
      )}
    >
      <span key={v ?? "none"} className={cn(v != null && "apta-tick")}>
        {v ?? "–"}
      </span>
    </Td>
  );
}

/** Jobs the pre-filter stored as rejected in the last 24 hours, best score first. */
function RejectedToday() {
  const toast = useToast();
  const jobs = useJobs({
    status: ["rejected"],
    new_within_hours: 24,
    sort: "prefilter_score",
    order: "desc",
    limit: 200,
  });
  const setStatus = useSetJobStatus();
  // Only ingestion's rejections; jobs rejected by hand have no reasons.
  const items = (jobs.data?.items ?? []).filter((j) => (j.rejected_because?.length ?? 0) > 0);

  return (
    <section aria-labelledby="rejected-heading">
      <h2 id="rejected-heading" className="px-4 pt-3 pb-1 text-xs font-semibold text-fg-muted uppercase">
        Filtered out in the last 24 hours {jobs.data && `(${items.length})`}
      </h2>
      <p className="px-4 pb-2 text-xs text-fg-muted">
        Restore one if the filter got it wrong, then adjust the{" "}
        <Link href="/settings#search" className="underline hover:text-fg">
          search preferences
        </Link>
        .
      </p>
      {jobs.isPending ? (
        <StatePanel loading title="Loading…" />
      ) : jobs.isError ? (
        <StatePanel tone="danger" title="Couldn't load rejected jobs.">
          {jobs.error.message}
        </StatePanel>
      ) : items.length === 0 ? (
        <StatePanel title="Nothing filtered out in the last 24 hours." />
      ) : (
        <Table>
          <THead>
            <tr>
              <Th className="text-right">Pre</Th>
              <Th className="w-1/3">Title</Th>
              <Th className="max-sm:hidden">Company</Th>
              <Th className="max-sm:hidden">Source</Th>
              <Th className="max-sm:hidden">Posted</Th>
              <Th className="w-2/3">Why</Th>
              <Th />
            </tr>
          </THead>
          <TBody>
            {items.map((j) => (
              <Tr key={j.id} data-job-id={j.id}>
                <Td className="text-right font-mono text-xs tabular-nums" title={scoreReasons(j)}>
                  {j.prefilter_score ?? "–"}
                </Td>
                <Td className="max-w-0" title={j.title}>
                  <div className="flex items-center">
                    <Link href={`/jobs/${j.id}`} className="touch block truncate hover:underline max-sm:leading-[44px]">
                      {j.title}
                    </Link>
                    {j.source_url && (
                      <a
                        href={j.source_url}
                        target="_blank"
                        rel="noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        className="touch ml-1.5 inline-flex shrink-0 items-center justify-center text-fg-muted hover:text-fg"
                        title="Original posting"
                        aria-label={`Original posting: ${j.title}`}
                        data-testid="job-link"
                      >
                        ↗
                      </a>
                    )}
                  </div>
                </Td>
                <Td className="max-w-40 truncate max-sm:hidden" title={j.company}>
                  {j.company}
                </Td>
                <Td className="whitespace-nowrap text-fg-muted max-sm:hidden">{sourceLabel(j.source)}</Td>
                <Td className="whitespace-nowrap text-fg-muted max-sm:hidden" title={postedLabel(j.posted_at).title}>
                  {postedLabel(j.posted_at).text}
                </Td>
                <Td className="max-w-0 truncate text-fg-muted" title={j.rejected_because?.join("\n")}>
                  {j.rejected_because?.join("; ")}
                </Td>
                <Td>
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={setStatus.isPending}
                    onClick={() =>
                      setStatus.mutate(
                        { id: j.id, status: "queued" },
                        { onSuccess: () => toast(`Restored to queue: ${j.title}`, "ok") },
                      )
                    }
                  >
                    Restore
                  </Button>
                </Td>
              </Tr>
            ))}
          </TBody>
        </Table>
      )}
    </section>
  );
}
