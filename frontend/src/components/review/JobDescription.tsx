"use client";

import { useMemo, useState, type FormEvent } from "react";

import { Button, cn, useToast } from "@/components/ui";
import { countKeywords } from "@/lib/highlight";
import { useUpdateJob } from "@/lib/queries";
import type { Job } from "@/lib/types";

import { Highlighted, KEYWORD_STYLES } from "./Highlighted";

const field = "h-7 w-full rounded border border-border bg-bg px-2 placeholder:text-fg-muted";

/** Left pane: the posting, with the draft's matched keywords and the CV's gaps marked.
 *
 * "Edit job" fixes the title, company, location or description (an ingested posting can
 * miss details). The API refuses while the job is analyzing or approved; `locked` says why.
 */
export function JobDescription({
  job,
  matched,
  missing,
  hasDraft,
  locked,
}: {
  job: Job;
  matched: string[];
  missing: string[];
  hasDraft: boolean;
  locked?: string;
}) {
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const counts = useMemo(
    () => countKeywords(job.description, [...matched, ...missing]),
    [job.description, matched, missing],
  );
  const notInText = matched.filter((k) => !counts[k.trim()]);

  if (editing)
    return (
      <JobForm
        job={job}
        onClose={() => setEditing(false)}
        onSaved={() => {
          setEditing(false);
          toast(hasDraft ? "Job saved. Regenerate to tailor the draft to the changes." : "Job saved.", "ok");
        }}
      />
    );

  return (
    <div className="p-4">
      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-fg-muted">
        <span>
          <mark className={cn("px-1", KEYWORD_STYLES.matched)}>matched</mark> in your draft ({matched.length})
        </span>
        <span>
          <mark className={cn("px-1", KEYWORD_STYLES.missing)}>missing</mark> from your CV ({missing.length})
        </span>
        <span className="ml-auto flex items-center gap-3">
          {job.source_url && (
            <a
              href={job.source_url}
              target="_blank"
              rel="noreferrer"
              className="touch inline-flex items-center text-accent hover:underline"
            >
              Original posting ↗
            </a>
          )}
          <button
            type="button"
            onClick={() => (locked ? toast(locked) : setEditing(true))}
            className={cn("touch inline-flex items-center hover:text-fg", locked && "opacity-60")}
            title={locked ?? "Fix the title, company, location or description"}
            data-testid="edit-job"
          >
            Edit job
          </button>
        </span>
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

function JobForm({ job, onClose, onSaved }: { job: Job; onClose: () => void; onSaved: () => void }) {
  const update = useUpdateJob();

  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const text = (k: string) => String(f.get(k) ?? "").trim();
    update.mutate(
      {
        id: job.id,
        title: text("title"),
        company: text("company"),
        location: text("location") || null,
        description: text("description"),
      },
      { onSuccess: onSaved },
    );
  };

  return (
    <form
      onSubmit={submit}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          onClose();
        } else if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
          e.preventDefault();
          e.currentTarget.requestSubmit();
        }
      }}
      className="grid gap-2 p-4"
      data-testid="job-form"
    >
      <div className="grid gap-2 sm:grid-cols-3">
        <input name="title" required maxLength={300} defaultValue={job.title} aria-label="Title" className={field} />
        <input
          name="company"
          required
          maxLength={200}
          defaultValue={job.company}
          aria-label="Company"
          className={field}
        />
        <input
          name="location"
          maxLength={200}
          defaultValue={job.location ?? ""}
          placeholder="Location (optional)"
          aria-label="Location"
          className={field}
        />
      </div>
      <textarea
        name="description"
        required
        rows={20}
        defaultValue={job.description}
        aria-label="Description"
        autoFocus
        className="w-full resize-y rounded border border-border bg-bg p-2 leading-relaxed"
      />
      {update.error && (
        <p role="alert" className="text-xs text-danger">
          {update.error.message}
        </p>
      )}
      <div className="flex items-center gap-2">
        <span className="text-xs text-fg-muted">The draft isn&apos;t changed. Regenerate after saving to use the edits.</span>
        <Button size="sm" variant="ghost" className="ml-auto" onClick={onClose}>
          Cancel
        </Button>
        <Button size="sm" variant="primary" type="submit" disabled={update.isPending}>
          {update.isPending ? "Saving…" : "Save job"}
        </Button>
      </div>
    </form>
  );
}
