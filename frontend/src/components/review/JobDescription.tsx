"use client";

import { useMemo } from "react";

import { cn } from "@/components/ui";
import { countKeywords } from "@/lib/highlight";
import type { Job } from "@/lib/types";

import { Highlighted, KEYWORD_STYLES } from "./Highlighted";

/** Left pane: the posting, with the draft's matched keywords and the CV's gaps marked. */
export function JobDescription({ job, matched, missing }: { job: Job; matched: string[]; missing: string[] }) {
  const counts = useMemo(
    () => countKeywords(job.description, [...matched, ...missing]),
    [job.description, matched, missing],
  );
  const notInText = matched.filter((k) => !counts[k.trim()]);

  return (
    <div className="p-4">
      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-fg-muted">
        <span>
          <mark className={cn("px-1", KEYWORD_STYLES.matched)}>matched</mark> in your draft ({matched.length})
        </span>
        <span>
          <mark className={cn("px-1", KEYWORD_STYLES.missing)}>missing</mark> from your CV ({missing.length})
        </span>
        {job.source_url && (
          <a
            href={job.source_url}
            target="_blank"
            rel="noreferrer"
            className="touch ml-auto inline-flex items-center text-accent hover:underline"
          >
            Original posting ↗
          </a>
        )}
      </div>
      {notInText.length > 0 && (
        <p className="mb-3 text-xs text-fg-muted">
          Matched but worded differently in the posting: {notInText.join(", ")}
        </p>
      )}
      <div className="leading-relaxed whitespace-pre-wrap" data-testid="job-description">
        <Highlighted text={job.description} groups={{ matched, missing }} />
      </div>
    </div>
  );
}
