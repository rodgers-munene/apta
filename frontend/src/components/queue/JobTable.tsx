"use client";

import { useEffect, useRef } from "react";

import { cn, StatusBadge, Table, TBody, Td, Th, THead, Tr } from "@/components/ui";
import { postedLabel, scoreReasons, sourceLabel } from "@/lib/jobLabels";
import type { JobListItem, JobSort, SortOrder } from "@/lib/types";

const score = (s?: number | null) => (s == null ? "–" : `${s}`);

type Props = {
  jobs: JobListItem[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onOpen: (id: string) => void;
  sort: JobSort;
  order: SortOrder;
  onSort: (sort: JobSort) => void;
};

export function JobTable({ jobs, selectedId, onSelect, onOpen, sort, order, onSort }: Props) {
  const selectedRow = useRef<HTMLTableRowElement>(null);

  // Keep the keyboard selection on screen.
  useEffect(() => {
    selectedRow.current?.scrollIntoView({ block: "nearest" });
  }, [selectedId]);

  const sortable = (key: JobSort, label: string, className?: string) => (
    <Th className={className} aria-sort={sort === key ? (order === "asc" ? "ascending" : "descending") : "none"}>
      <button
        type="button"
        onClick={() => onSort(key)}
        onMouseDown={(e) => e.preventDefault()} // don't take focus from the keyboard shortcuts
        className={cn("inline-flex items-center gap-1 uppercase hover:text-fg", sort === key && "text-fg")}
      >
        {label}
        <span aria-hidden className={cn("w-2", sort !== key && "invisible")}>
          {order === "asc" ? "↑" : "↓"}
        </span>
      </button>
    </Th>
  );

  return (
    <Table>
      <THead>
        <tr>
          <Th>Status</Th>
          {sortable("prefilter_score", "Pre", "text-right")}
          {sortable("match_score", "Match", "text-right")}
          <Th className="w-full">Title</Th>
          {sortable("company", "Company")}
          <Th>Location</Th>
          <Th>Source</Th>
          <Th title="When the source says it was posted">Posted</Th>
          {sortable("fetched_on", "Fetched")}
          <Th className="text-right" title="Revisions (drafts)">
            Rev.
          </Th>
        </tr>
      </THead>
      <TBody>
        {jobs.map((job) => {
          const selected = job.id === selectedId;
          const posted = postedLabel(job.posted_at);
          return (
            <Tr
              key={job.id}
              ref={selected ? selectedRow : undefined}
              selected={selected}
              data-job-id={job.id}
              onClick={() => onSelect(job.id)}
              onDoubleClick={() => onOpen(job.id)}
              className={cn("cursor-default", job.status === "rejected" && "text-fg-muted")}
            >
              <Td title={job.status === "failed" && job.error ? job.error : undefined}>
                <StatusBadge status={job.status} />
              </Td>
              <Td
                className="text-right font-mono text-xs text-fg-muted"
                title={scoreReasons(job)}
                data-testid="prefilter-score"
              >
                {score(job.prefilter_score)}
              </Td>
              <Td className="text-right font-mono text-xs">
                <span key={job.match_score ?? "none"} className={cn(job.match_score != null && "apta-tick")}>
                  {score(job.match_score)}
                </span>
              </Td>
              <Td className="max-w-0" title={job.title}>
                <div className="flex items-baseline">
                  <span className="truncate">{job.title}</span>
                  {job.source_url && (
                    <a
                      href={job.source_url}
                      target="_blank"
                      rel="noreferrer"
                      onClick={(e) => e.stopPropagation()}
                      className="ml-1.5 shrink-0 text-fg-muted hover:text-fg"
                      title="Original posting"
                      aria-label={`Original posting: ${job.title}`}
                      data-testid="job-link"
                    >
                      ↗
                    </a>
                  )}
                </div>
              </Td>
              <Td className="max-w-48 truncate" title={job.company}>
                {job.company}
              </Td>
              <Td className="max-w-40 truncate text-fg-muted">{job.location ?? ""}</Td>
              <Td className="max-w-32 truncate text-fg-muted" title={job.source}>
                {sourceLabel(job.source)}
              </Td>
              <Td
                className="font-mono text-xs whitespace-nowrap text-fg-muted"
                title={posted.title}
                data-testid="posted"
              >
                {posted.text}
              </Td>
              <Td className="font-mono text-xs text-fg-muted">{job.fetched_on}</Td>
              <Td className="text-right font-mono text-xs text-fg-muted">{job.revision_count}</Td>
            </Tr>
          );
        })}
      </TBody>
    </Table>
  );
}
