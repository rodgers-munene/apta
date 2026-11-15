"use client";

import { forwardRef, useEffect, useState } from "react";

import { Button, cn, Kbd } from "@/components/ui";

import { STATUSES, type QueueParams } from "./useQueueParams";

const label = (s: string) => s.replace("_", " ");

type Props = { params: QueueParams; update: (p: Partial<QueueParams>) => void };

/** Status chips, a date picker and a search box. `ref` is the search input (`/` focuses it). */
export const QueueFilters = forwardRef<HTMLInputElement, Props>(function QueueFilters({ params, update }, ref) {
  // Search is typed locally and pushed to the URL after a pause.
  const [q, setQ] = useState(params.q ?? "");
  useEffect(() => setQ(params.q ?? ""), [params.q]);
  useEffect(() => {
    const t = setTimeout(() => (q.trim() || undefined) !== params.q && update({ q: q.trim() || undefined }), 250);
    return () => clearTimeout(t);
  }, [q, params.q, update]);

  const toggle = (s: (typeof STATUSES)[number]) =>
    update({ status: params.status.includes(s) ? params.status.filter((x) => x !== s) : [...params.status, s] });

  const filtered = params.status.length > 0 || !!params.fetched_on || !!params.q;

  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-1.5">
      <div role="group" aria-label="Filter by status" className="flex flex-wrap gap-1">
        {STATUSES.map((s) => {
          const on = params.status.includes(s);
          return (
            <button
              key={s}
              type="button"
              aria-pressed={on}
              onClick={() => toggle(s)}
              onMouseDown={(e) => e.preventDefault()} // keep focus on the page for shortcuts
              className={cn(
                "h-6 rounded-full border px-2 text-xs",
                on ? "border-accent bg-accent/10 text-fg" : "border-border text-fg-muted hover:text-fg",
              )}
            >
              {label(s)}
            </button>
          );
        })}
      </div>
      <label className="flex items-center gap-1.5 text-xs text-fg-muted">
        Fetched
        <input
          type="date"
          value={params.fetched_on ?? ""}
          onChange={(e) => update({ fetched_on: e.target.value || undefined })}
          className="h-6 rounded border border-border bg-bg px-1 text-xs text-fg"
        />
      </label>
      <div className="relative ml-auto">
        <input
          ref={ref}
          type="search"
          value={q}
          placeholder="Search title or company"
          aria-label="Search title or company"
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape" || e.key === "Enter") {
              e.preventDefault();
              e.currentTarget.blur();
            }
          }}
          className="h-6 w-56 rounded border border-border bg-bg pr-6 pl-2 text-xs placeholder:text-fg-muted"
        />
        <Kbd keys="/" className="pointer-events-none absolute top-0.5 right-1" />
      </div>
      {filtered && (
        <Button size="sm" variant="ghost" onClick={() => update({ status: [], fetched_on: undefined, q: undefined })}>
          Clear
        </Button>
      )}
    </div>
  );
});
