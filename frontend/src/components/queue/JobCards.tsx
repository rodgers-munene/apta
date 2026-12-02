"use client";

import { Button, cn, StatusBadge } from "@/components/ui";
import { postedLabel, sourceLabel } from "@/lib/jobLabels";
import { REJECTABLE, TAILORABLE } from "@/lib/queries";
import type { JobListItem } from "@/lib/types";

type Props = {
  jobs: JobListItem[];
  onOpen: (id: string) => void;
  onTailor: (job: JobListItem) => void;
  onReject: (job: JobListItem) => void;
  busy: boolean;
};

/** The queue on a phone: one card per job. Tap the card to open it; tailor and reject have their own buttons. */
export function JobCards({ jobs, onOpen, onTailor, onReject, busy }: Props) {
  return (
    <ul className="divide-y divide-border" data-testid="job-cards">
      {jobs.map((job) => {
        const posted = postedLabel(job.posted_at);
        const canTailor = TAILORABLE.includes(job.status);
        const canReject = job.status === "rejected" || REJECTABLE.includes(job.status);
        return (
          <li
            key={job.id}
            data-job-id={job.id}
            className={cn("px-4 py-2", job.status === "rejected" && "text-fg-muted")}
          >
            <button
              type="button"
              onClick={() => onOpen(job.id)}
              className="grid w-full gap-0.5 text-left"
              aria-label={`Open ${job.title} at ${job.company}`}
            >
              <span className="flex items-center gap-2">
                <StatusBadge status={job.status} />
                {job.match_score != null && (
                  <span className="font-mono text-xs" title="Match score">
                    match {job.match_score}
                  </span>
                )}
                {job.prefilter_score != null && (
                  <span className="font-mono text-xs text-fg-muted" title="Pre-filter score">
                    pre {job.prefilter_score}
                  </span>
                )}
                <span className="ml-auto font-mono text-xs text-fg-muted">{posted.text}</span>
              </span>
              <span className="font-medium">{job.title}</span>
              <span className="text-xs text-fg-muted">
                {job.company}
                {job.location ? ` · ${job.location}` : ""} · {sourceLabel(job.source)}
              </span>
            </button>
            {(canTailor || canReject || job.source_url) && (
              <div className="mt-1 flex flex-wrap items-center gap-2">
                {canTailor && (
                  <Button size="sm" variant="primary" disabled={busy} onClick={() => onTailor(job)}>
                    Tailor
                  </Button>
                )}
                {canReject && (
                  <Button size="sm" disabled={busy} onClick={() => onReject(job)}>
                    {job.status === "rejected" ? "Restore" : "Reject"}
                  </Button>
                )}
                {job.source_url && (
                  <a
                    href={job.source_url}
                    target="_blank"
                    rel="noreferrer"
                    className="touch ml-auto flex items-center text-xs text-fg-muted hover:text-fg"
                    data-testid="job-link"
                  >
                    Original posting ↗
                  </a>
                )}
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
