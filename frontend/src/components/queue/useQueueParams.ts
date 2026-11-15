"use client";

// The queue's filters and sort live in the URL (?status=queued&status=failed&sort=match_score),
// so a filtered view survives a reload, Back from the review screen, and can be bookmarked.
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useMemo } from "react";

import type { JobsParams } from "@/lib/queries";
import type { JobSort, JobStatus, SortOrder } from "@/lib/types";

export const STATUSES: readonly JobStatus[] = ["queued", "analyzing", "in_review", "failed", "approved", "rejected"];
const SORTS: readonly JobSort[] = ["fetched_on", "created_at", "match_score", "company"];

/** First click on a column sorts in its natural direction. */
export const DEFAULT_ORDER: Record<JobSort, SortOrder> = {
  fetched_on: "desc",
  created_at: "desc",
  match_score: "desc",
  company: "asc",
};

export type QueueParams = {
  status: JobStatus[];
  fetched_on?: string;
  q?: string;
  sort: JobSort;
  order: SortOrder;
};

export function useQueueParams() {
  const search = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();

  const params = useMemo<QueueParams>(() => {
    const sort = search.get("sort") as JobSort | null;
    const order = search.get("order");
    const s = sort && SORTS.includes(sort) ? sort : "fetched_on";
    return {
      status: search.getAll("status").filter((x): x is JobStatus => STATUSES.includes(x as JobStatus)),
      fetched_on: /^\d{4}-\d{2}-\d{2}$/.test(search.get("fetched_on") ?? "") ? search.get("fetched_on")! : undefined,
      q: search.get("q")?.trim() || undefined,
      sort: s,
      order: order === "asc" || order === "desc" ? order : DEFAULT_ORDER[s],
    };
  }, [search]);

  const update = useCallback(
    (patch: Partial<QueueParams>) => {
      const next = { ...params, ...patch };
      const sp = new URLSearchParams();
      next.status.forEach((st) => sp.append("status", st));
      if (next.fetched_on) sp.set("fetched_on", next.fetched_on);
      if (next.q) sp.set("q", next.q);
      if (next.sort !== "fetched_on" || next.order !== DEFAULT_ORDER.fetched_on) {
        sp.set("sort", next.sort);
        sp.set("order", next.order);
      }
      const qs = sp.toString();
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
    },
    [params, pathname, router],
  );

  const api = useMemo<JobsParams>(
    () => ({
      status: params.status.length ? params.status : undefined,
      fetched_on: params.fetched_on,
      q: params.q,
      sort: params.sort,
      order: params.order,
      limit: 200,
    }),
    [params],
  );

  return { params, api, update };
}
