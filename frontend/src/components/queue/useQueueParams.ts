"use client";

// The queue's filters, sort and page live in the URL (?status=queued&source=remotive&new=1&sort=match_score&page=2),
// so a filtered view survives a reload, Back from the review screen, and can be bookmarked.
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo } from "react";

import { PAGE_SIZE, parsePage } from "@/components/ui";
import type { JobsParams } from "@/lib/queries";
import type { JobSort, JobStatus, SortOrder } from "@/lib/types";

export const STATUSES: readonly JobStatus[] = ["queued", "analyzing", "in_review", "failed", "approved", "rejected"];
const SORTS: readonly JobSort[] = ["fetched_on", "created_at", "match_score", "prefilter_score", "company"];

/** First click on a column sorts in its natural direction. */
export const DEFAULT_ORDER: Record<JobSort, SortOrder> = {
  fetched_on: "desc",
  created_at: "desc",
  match_score: "desc",
  prefilter_score: "desc",
  company: "asc",
};

export type QueueParams = {
  status: JobStatus[];
  fetched_on?: string;
  q?: string;
  source: string[];
  /** Only jobs added in the last 24 hours ("New since yesterday"). */
  fresh: boolean;
  sort: JobSort;
  order: SortOrder;
  /** From 1; PAGE_SIZE jobs a page. */
  page: number;
};

/** Read queue filters from a query string, ignoring anything invalid. */
export function parseQueueParams(search: URLSearchParams): QueueParams {
  const sort = search.get("sort") as JobSort | null;
  const order = search.get("order");
  const s = sort && SORTS.includes(sort) ? sort : "fetched_on";
  const date = search.get("fetched_on") ?? "";
  return {
    status: search.getAll("status").filter((x): x is JobStatus => STATUSES.includes(x as JobStatus)),
    fetched_on: /^\d{4}-\d{2}-\d{2}$/.test(date) ? date : undefined,
    q: search.get("q")?.trim() || undefined,
    source: search.getAll("source").filter((x) => /^[a-z0-9_]{1,50}$/.test(x)),
    fresh: search.get("new") === "1",
    sort: s,
    order: order === "asc" || order === "desc" ? order : DEFAULT_ORDER[s],
    page: parsePage(search.get("page")),
  };
}

export function queueQueryString(p: QueueParams): string {
  const sp = new URLSearchParams();
  p.status.forEach((st) => sp.append("status", st));
  if (p.fetched_on) sp.set("fetched_on", p.fetched_on);
  if (p.q) sp.set("q", p.q);
  p.source.forEach((src) => sp.append("source", src));
  if (p.fresh) sp.set("new", "1");
  if (p.sort !== "fetched_on" || p.order !== DEFAULT_ORDER.fetched_on) {
    sp.set("sort", p.sort);
    sp.set("order", p.order);
  }
  if (p.page > 1) sp.set("page", String(p.page));
  return sp.toString();
}

/** GET /jobs params for a queue view. The queue and the review screen share this, and so share the cache. */
export function toApiParams(p: QueueParams): JobsParams {
  return {
    status: p.status.length ? p.status : undefined,
    fetched_on: p.fetched_on,
    q: p.q,
    source: p.source.length ? p.source : undefined,
    new_within_hours: p.fresh ? 24 : undefined,
    sort: p.sort,
    order: p.order,
    limit: PAGE_SIZE,
    offset: (p.page - 1) * PAGE_SIZE,
  };
}

// The review screen moves through jobs in the order of the queue you came from
// ([ and ]). The queue's query string is remembered per tab for that.
const LAST_QUEUE_KEY = "apta.lastQueue";

export function rememberQueue(qs: string) {
  try {
    sessionStorage.setItem(LAST_QUEUE_KEY, qs);
  } catch {
    // Storage blocked: [ and ] fall back to the default queue order.
  }
}

export function lastQueue(): string {
  try {
    return sessionStorage.getItem(LAST_QUEUE_KEY) ?? "";
  } catch {
    return "";
  }
}

export function useQueueParams() {
  const search = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();

  const params = useMemo(() => parseQueueParams(search), [search]);

  useEffect(() => rememberQueue(queueQueryString(params)), [params]);

  const update = useCallback(
    (patch: Partial<QueueParams>) => {
      // New filters or a new sort start again at page 1.
      const qs = queueQueryString({ ...params, page: 1, ...patch });
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
    },
    [params, pathname, router],
  );

  const api = useMemo(() => toApiParams(params), [params]);

  return { params, api, update };
}

/** Any filter set (sort aside). */
export const isFiltered = (p: QueueParams) =>
  p.status.length > 0 || !!p.fetched_on || !!p.q || p.source.length > 0 || p.fresh;

export const NO_FILTERS: Partial<QueueParams> = {
  status: [],
  fetched_on: undefined,
  q: undefined,
  source: [],
  fresh: false,
};
