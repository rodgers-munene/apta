"use client";

import { Button } from "./Button";
import { Kbd } from "./Kbd";

/** Rows per page in the queue and the Applications list. */
export const PAGE_SIZE = 50;

/** The `?page=` value: a whole number from 1; anything else is page 1. */
export function parsePage(value: string | null): number {
  const n = Number(value);
  return Number.isInteger(n) && n >= 1 && n <= 10_000 ? n : 1;
}

export const pageCount = (total: number) => Math.max(1, Math.ceil(total / PAGE_SIZE));

/** "51–100 of 342", or "342 jobs" when everything fits on one page. */
export function rangeLabel(page: number, shown: number, total: number, noun: [string, string]): string {
  if (total <= PAGE_SIZE && page === 1) return `${total} ${total === 1 ? noun[0] : noun[1]}`;
  if (shown === 0) return `0 of ${total}`;
  const first = (page - 1) * PAGE_SIZE + 1;
  return `${first}–${first + shown - 1} of ${total}`;
}

/** Previous / next page, under a list. Hidden when everything fits on one page. */
export function Pager({
  page,
  total,
  onPage,
  busy = false,
}: {
  page: number;
  total: number;
  onPage: (page: number) => void;
  busy?: boolean;
}) {
  const pages = pageCount(total);
  if (pages <= 1 && page <= 1) return null;
  return (
    <nav
      aria-label="Pages"
      className="flex min-h-9 items-center justify-center gap-3 border-t border-border px-4 text-xs text-fg-muted"
    >
      <Button size="sm" variant="ghost" onClick={() => onPage(page - 1)} disabled={page <= 1 || busy}>
        <Kbd keys="[" /> Previous
      </Button>
      <span className="font-mono tabular-nums" aria-live="polite">
        Page {page} of {pages}
      </span>
      <Button size="sm" variant="ghost" onClick={() => onPage(page + 1)} disabled={page >= pages || busy}>
        Next <Kbd keys="]" />
      </Button>
    </nav>
  );
}
