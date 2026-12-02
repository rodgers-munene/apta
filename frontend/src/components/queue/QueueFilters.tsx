"use client";

import { forwardRef, useEffect, useState } from "react";

import { Button, cn, Kbd } from "@/components/ui";

import { sourceLabel } from "@/lib/jobLabels";
import { useJobSources } from "@/lib/queries";
import { useIsMobile } from "@/lib/useIsMobile";

import { isFiltered, NO_FILTERS, STATUSES, type QueueParams } from "./useQueueParams";

const label = (s: string) => s.replace("_", " ");

type Props = { params: QueueParams; update: (p: Partial<QueueParams>) => void };

/** Status chips, "new", source and date filters, and a search box. `ref` is the search input (`/` focuses it). */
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

  const filtered = isFiltered(params);
  const sources = useJobSources();
  // On a phone the chips and pickers fold away behind a button; the search box stays.
  const mobile = useIsMobile();
  const [shown, setShown] = useState(false);
  const active = params.status.length + params.source.length + Number(params.fresh) + Number(!!params.fetched_on);
  const chip = (on: boolean) =>
    cn(
      "h-6 rounded-full border px-2 text-xs",
      on ? "border-accent bg-accent/10 text-fg" : "border-border text-fg-muted hover:text-fg",
    );

  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-1.5">
      {mobile && (
        <Button size="sm" aria-expanded={shown} onClick={() => setShown(!shown)} data-testid="filters-toggle">
          Filters{active ? ` (${active})` : ""} {shown ? "▴" : "▾"}
        </Button>
      )}
      {(!mobile || shown) && (
        <>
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
                  className={chip(on)}
                >
                  {label(s)}
                </button>
              );
            })}
          </div>
          <button
            type="button"
            aria-pressed={params.fresh}
            onClick={() => update({ fresh: !params.fresh })}
            onMouseDown={(e) => e.preventDefault()}
            className={chip(params.fresh)}
            title="Jobs added in the last 24 hours"
          >
            new since yesterday
          </button>
          <label className="flex items-center gap-1.5 text-xs text-fg-muted">
            Source
            <select
              value={params.source.length === 1 ? params.source[0] : ""}
              onChange={(e) => update({ source: e.target.value ? [e.target.value] : [] })}
              className="h-6 rounded border border-border bg-bg px-1 text-xs text-fg"
            >
              <option value="">All</option>
              {(sources.data ?? []).map((s) => (
                <option key={s.source} value={s.source}>
                  {sourceLabel(s.source)} ({s.count})
                </option>
              ))}
              {params.source.length === 1 && !sources.data?.some((s) => s.source === params.source[0]) && (
                <option value={params.source[0]}>{sourceLabel(params.source[0])}</option>
              )}
            </select>
          </label>
          <label className="flex items-center gap-1.5 text-xs text-fg-muted">
            Fetched
            <input
              type="date"
              value={params.fetched_on ?? ""}
              onChange={(e) => update({ fetched_on: e.target.value || undefined })}
              className="h-6 rounded border border-border bg-bg px-1 text-xs text-fg"
            />
          </label>
        </>
      )}
      <div className="relative ml-auto max-sm:order-first max-sm:w-full">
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
          className="h-6 w-56 rounded border border-border bg-bg pr-6 pl-2 text-xs placeholder:text-fg-muted max-sm:w-full"
        />
        <Kbd keys="/" className="pointer-events-none absolute top-0.5 right-1" />
      </div>
      {filtered && (
        <Button size="sm" variant="ghost" onClick={() => update(NO_FILTERS)}>
          Clear
        </Button>
      )}
    </div>
  );
});
