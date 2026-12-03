"use client";

// Filters, sort and page for the Applications view live in the URL (?status=interviewing&due=1&q=acme&page=2),
// like the queue's, so a filtered view survives a reload and Back from the review screen.
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useMemo } from "react";

import { PAGE_SIZE, parsePage } from "@/components/ui";
import type { ApplicationsParams } from "@/lib/queries";
import type { ApplicationSort, ApplicationStatus, SortOrder } from "@/lib/types";

import { APP_STATUSES } from "./labels";

const SORTS: readonly ApplicationSort[] = ["applied_at", "status_changed_at", "follow_up_on", "company"];

export const DEFAULT_ORDER: Record<ApplicationSort, SortOrder> = {
  applied_at: "desc",
  status_changed_at: "desc",
  follow_up_on: "asc",
  company: "asc",
};

export type AppParams = {
  status: ApplicationStatus[];
  q?: string;
  from?: string;
  to?: string;
  /** Only follow-ups due today or earlier. */
  due: boolean;
  sort: ApplicationSort;
  order: SortOrder;
  /** From 1; PAGE_SIZE applications a page. */
  page: number;
};

const isDay = (s: string | null): s is string => !!s && /^\d{4}-\d{2}-\d{2}$/.test(s);

export function parseAppParams(search: URLSearchParams): AppParams {
  const sort = search.get("sort") as ApplicationSort | null;
  const s = sort && SORTS.includes(sort) ? sort : "applied_at";
  const order = search.get("order");
  const from = search.get("from");
  const to = search.get("to");
  return {
    status: search
      .getAll("status")
      .filter((x): x is ApplicationStatus => APP_STATUSES.includes(x as ApplicationStatus)),
    q: search.get("q")?.trim() || undefined,
    from: isDay(from) ? from : undefined,
    to: isDay(to) ? to : undefined,
    due: search.get("due") === "1",
    sort: s,
    order: order === "asc" || order === "desc" ? order : DEFAULT_ORDER[s],
    page: parsePage(search.get("page")),
  };
}

export function appQueryString(p: AppParams): string {
  const sp = new URLSearchParams();
  p.status.forEach((s) => sp.append("status", s));
  if (p.q) sp.set("q", p.q);
  if (p.from) sp.set("from", p.from);
  if (p.to) sp.set("to", p.to);
  if (p.due) sp.set("due", "1");
  if (p.sort !== "applied_at" || p.order !== DEFAULT_ORDER.applied_at) {
    sp.set("sort", p.sort);
    sp.set("order", p.order);
  }
  if (p.page > 1) sp.set("page", String(p.page));
  return sp.toString();
}

export function toAppApiParams(p: AppParams): ApplicationsParams {
  return {
    status: p.status.length ? p.status : undefined,
    q: p.q,
    applied_from: p.from,
    applied_to: p.to,
    follow_up_due: p.due || undefined,
    sort: p.sort,
    order: p.order,
    limit: PAGE_SIZE,
    offset: (p.page - 1) * PAGE_SIZE,
  };
}

export const isAppFiltered = (p: AppParams) => p.status.length > 0 || !!p.q || !!p.from || !!p.to || p.due;

export const NO_APP_FILTERS: Partial<AppParams> = {
  status: [],
  q: undefined,
  from: undefined,
  to: undefined,
  due: false,
};

export function useApplicationsParams() {
  const search = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const params = useMemo(() => parseAppParams(search), [search]);
  const update = useCallback(
    (patch: Partial<AppParams>) => {
      // New filters or a new sort start again at page 1.
      const qs = appQueryString({ ...params, page: 1, ...patch });
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
    },
    [params, pathname, router],
  );
  const api = useMemo(() => toAppApiParams(params), [params]);
  return { params, api, update };
}
