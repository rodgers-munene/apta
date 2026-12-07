"use client";

import { useRouter } from "next/navigation";
import { forwardRef, useEffect, useRef, useState } from "react";

import {
  Button,
  cn,
  Kbd,
  pageCount,
  Pager,
  rangeLabel,
  StatePanel,
  StatusBadge,
  Table,
  TBody,
  Td,
  Th,
  THead,
  Tr,
  useToast,
} from "@/components/ui";
import { isUnreachable } from "@/lib/api";
import { useHotkeys } from "@/lib/hotkeys";
import { useIsMobile } from "@/lib/useIsMobile";
import { useApplications, useChangeApplicationStatus, useUndoApplicationStatus } from "@/lib/queries";
import type { ApplicationCounts, ApplicationListItem, ApplicationSort, ApplicationStatus } from "@/lib/types";

import { ApplicationDetail, type DetailHandle } from "./ApplicationDetail";
import { APP_STATUSES, relativeDay, shortDate, STATUS_KEYS } from "./labels";
import {
  DEFAULT_ORDER,
  isAppFiltered,
  NO_APP_FILTERS,
  useApplicationsParams,
  type AppParams,
} from "./useApplicationsParams";

/** Mirrors the API's allowed changes; the API has the final say. */
export const NEXT: Record<ApplicationStatus, ApplicationStatus[]> = {
  applied: ["interviewing", "offer", "rejected", "withdrawn"],
  interviewing: ["offer", "rejected", "withdrawn"],
  offer: ["rejected", "withdrawn"],
  rejected: [],
  withdrawn: [],
};

/**
 * Applications you've recorded: filter by status or due follow-ups, move them on with the keyboard.
 * j/k select, Enter opens the job, i/o/x/w change status, z undoes, n notes, f follow-up,
 * [ and ] change page (PAGE_SIZE a page; the page is in the URL with the filters).
 * The detail panel has a button or field for each. On a phone the list is cards, and a
 * tapped card opens its detail full screen.
 */
export function ApplicationsView() {
  const router = useRouter();
  const toast = useToast();
  const { params, api, update } = useApplicationsParams();
  const apps = useApplications(api);
  const change = useChangeApplicationStatus();
  const undo = useUndoApplicationStatus();
  const search = useRef<HTMLInputElement>(null);
  const detail = useRef<DetailHandle>(null);
  const mobile = useIsMobile();
  const [detailShown, setDetailShown] = useState(false);

  const [selected, setSelected] = useState<{ id: string | null; index: number }>({ id: null, index: 0 });
  const items = apps.data?.items ?? [];
  let index = items.findIndex((a) => a.id === selected.id);
  if (index < 0) index = Math.min(selected.index, items.length - 1);
  const current: ApplicationListItem | undefined = items[index];

  const select = (i: number) => {
    const a = items[Math.max(0, Math.min(i, items.length - 1))];
    if (a) setSelected({ id: a.id, index: items.indexOf(a) });
  };
  const selectId = (id: string) =>
    setSelected({
      id,
      index: Math.max(
        0,
        items.findIndex((a) => a.id === id),
      ),
    });
  const open = (a: ApplicationListItem) => router.push(`/jobs/${a.job_id}`);

  // A new page starts at its top, with its first application selected.
  const list = useRef<HTMLDivElement>(null);
  const goToPage = (page: number) => {
    const to = Math.max(1, Math.min(page, pageCount(apps.data?.total ?? 0)));
    if (to === params.page) return;
    setSelected({ id: null, index: 0 });
    list.current?.scrollTo({ top: 0 });
    update({ page: to });
  };
  // Past the last page (a bookmarked page, or fewer applications now): go to the last one.
  const total = apps.data?.total;
  useEffect(() => {
    if (total !== undefined && params.page > pageCount(total) && !apps.isPlaceholderData)
      update({ page: pageCount(total) });
  }, [total, params.page, apps.isPlaceholderData, update]);

  const moveTo = (status: ApplicationStatus) => {
    if (!current) return;
    const { id, title } = current;
    if (!NEXT[current.status].includes(status)) {
      toast(
        NEXT[current.status].length
          ? `Can't go from ${current.status} to ${status}.`
          : `This application is ${current.status}. Press z to undo that.`,
      );
      return;
    }
    change.mutate(
      { id, body: { status, note: "" } },
      { onSuccess: () => toast(`${title}: ${status}. Press z to undo.`, "ok") },
    );
  };

  const undoCurrent = () => {
    if (!current) return;
    const { id, title } = current;
    undo.mutate(id, { onSuccess: (a) => toast(`${title}: back to ${a.status}.`) });
  };

  const sortBy = (sort: ApplicationSort) =>
    update({ sort, order: sort === params.sort ? (params.order === "asc" ? "desc" : "asc") : DEFAULT_ORDER[sort] });

  useHotkeys(
    [
      {
        keys: ["j", "arrowdown"],
        description: "Next application",
        group: "Applications",
        handler: () => select(index + 1),
      },
      {
        keys: ["k", "arrowup"],
        description: "Previous application",
        group: "Applications",
        handler: () => select(index - 1),
      },
      { keys: "enter", description: "Open the job", group: "Applications", handler: () => current && open(current) },
      ...Object.entries(STATUS_KEYS).map(([status, key]) => ({
        keys: key,
        description: `Mark ${status}`,
        group: "Applications",
        handler: () => moveTo(status as ApplicationStatus),
      })),
      { keys: "z", description: "Undo the last status change", group: "Applications", handler: undoCurrent },
      { keys: "n", description: "Edit notes", group: "Applications", handler: () => detail.current?.focusNotes() },
      {
        keys: "f",
        description: "Set the follow-up date",
        group: "Applications",
        handler: () => detail.current?.focusFollowUp(),
      },
      { keys: "/", description: "Search", group: "Applications", handler: () => search.current?.focus() },
      { keys: "r", description: "Refresh", group: "Applications", handler: () => void apps.refetch() },
      { keys: "[", description: "Previous page", group: "Applications", handler: () => goToPage(params.page - 1) },
      { keys: "]", description: "Next page", group: "Applications", handler: () => goToPage(params.page + 1) },
      {
        keys: "escape",
        description: "Leave a field",
        group: "Applications",
        allowInInputs: true,
        handler: () => (document.activeElement as HTMLElement | null)?.blur(),
      },
    ],
    [],
  );

  const data = apps.data;

  if (mobile && detailShown && current) {
    return (
      <div className="flex h-full flex-col">
        <div className="flex items-center border-b border-border px-2">
          <Button variant="ghost" onClick={() => setDetailShown(false)}>
            ← Applications
          </Button>
        </div>
        <div className="min-h-0 flex-1 overflow-auto" data-testid="application-detail">
          <ApplicationDetail key={current.id} ref={detail} id={current.id} onOpenJob={() => open(current)} />
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex min-h-9 items-center gap-3 border-b border-border px-4">
        <h1 className="text-sm font-semibold">Applications</h1>
        {data && (
          <span className="font-mono text-xs text-fg-muted tabular-nums" aria-live="polite">
            {rangeLabel(params.page, data.items.length, data.total, ["application", "applications"])}
          </span>
        )}
        <div className="ml-auto">
          <Button size="sm" variant="ghost" onClick={() => apps.refetch()} disabled={apps.isFetching}>
            {apps.isFetching ? "Refreshing…" : "Refresh"} <Kbd keys="r" />
          </Button>
        </div>
      </div>
      <Filters ref={search} params={params} update={update} counts={data?.counts} />
      <div className="flex min-h-0 flex-1">
        <div ref={list} className="min-h-0 min-w-0 flex-1 overflow-auto">
          {apps.isPending ? (
            <StatePanel loading title="Loading applications…" />
          ) : apps.isError ? (
            <StatePanel
              tone="danger"
              title={isUnreachable(apps.error) ? "The API isn't responding." : "Couldn't load applications."}
              actions={
                <Button size="sm" onClick={() => apps.refetch()} disabled={apps.isFetching}>
                  {apps.isFetching ? "Retrying…" : "Retry"} <Kbd keys="r" />
                </Button>
              }
            >
              {apps.error.message}
            </StatePanel>
          ) : items.length === 0 && params.page > 1 ? (
            <StatePanel loading title="Loading applications…" />
          ) : items.length === 0 ? (
            isAppFiltered(params) ? (
              <StatePanel
                title="No applications match these filters."
                actions={
                  <Button size="sm" onClick={() => update(NO_APP_FILTERS)}>
                    Clear filters
                  </Button>
                }
              />
            ) : (
              <StatePanel title="No applications yet.">
                Approve a draft, send it, then use Record application <Kbd keys="a" /> on the review screen to record it
                here.
              </StatePanel>
            )
          ) : mobile ? (
            <AppCards
              apps={items}
              onOpen={(id) => {
                selectId(id);
                setDetailShown(true);
              }}
            />
          ) : (
            <AppTable
              apps={items}
              selectedId={current?.id ?? null}
              onSelect={selectId}
              onOpen={open}
              sort={params.sort}
              order={params.order}
              onSort={sortBy}
            />
          )}
        </div>
        {current && !mobile && (
          <aside
            aria-label="Application"
            className="w-96 shrink-0 overflow-auto border-l border-border"
            data-testid="application-detail"
          >
            <ApplicationDetail key={current.id} ref={detail} id={current.id} onOpenJob={() => open(current)} />
          </aside>
        )}
      </div>
      {data && <Pager page={params.page} total={data.total} onPage={goToPage} busy={apps.isPlaceholderData} />}
      <footer className="flex h-7 items-center gap-4 border-t border-border px-4 text-xs text-fg-muted max-sm:hidden">
        <span className="flex items-center gap-1">
          <Kbd keys="j" />
          <Kbd keys="k" /> move
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="enter" /> open
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="i" />
          <Kbd keys="o" />
          <Kbd keys="x" />
          <Kbd keys="w" /> interviewing, offer, rejected, withdrawn
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="z" /> undo
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="n" /> notes
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="f" /> follow-up
        </span>
        <span className="flex items-center gap-1">
          <Kbd keys="[" />
          <Kbd keys="]" /> page
        </span>
        <span className="ml-auto flex items-center gap-1">
          <Kbd keys="?" /> all shortcuts
        </span>
      </footer>
    </div>
  );
}

const chip = (on: boolean) =>
  cn(
    "h-6 rounded-full border px-2 text-xs",
    on ? "border-accent bg-accent/10 text-fg" : "border-border text-fg-muted hover:text-fg",
  );

type FiltersProps = { params: AppParams; update: (p: Partial<AppParams>) => void; counts?: ApplicationCounts };

const Filters = forwardRef<HTMLInputElement, FiltersProps>(function Filters({ params, update, counts }, ref) {
  const [q, setQ] = useState(params.q ?? "");
  useEffect(() => setQ(params.q ?? ""), [params.q]);
  useEffect(() => {
    const t = setTimeout(() => (q.trim() || undefined) !== params.q && update({ q: q.trim() || undefined }), 250);
    return () => clearTimeout(t);
  }, [q, params.q, update]);

  const toggle = (s: ApplicationStatus) =>
    update({ status: params.status.includes(s) ? params.status.filter((x) => x !== s) : [...params.status, s] });
  const date = "h-6 rounded border border-border bg-bg px-1 text-xs text-fg";
  // On a phone the chips and dates fold away behind a button; the search box stays.
  const mobile = useIsMobile();
  const [shown, setShown] = useState(false);
  const active = params.status.length + Number(params.due) + Number(!!params.from) + Number(!!params.to);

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
            {APP_STATUSES.map((s) => (
              <button
                key={s}
                type="button"
                aria-pressed={params.status.includes(s)}
                onClick={() => toggle(s)}
                onMouseDown={(e) => e.preventDefault()}
                className={chip(params.status.includes(s))}
              >
                {s} <span className="font-mono tabular-nums opacity-70">{counts?.[s] ?? ""}</span>
              </button>
            ))}
          </div>
          <button
            type="button"
            aria-pressed={params.due}
            onClick={() => update({ due: !params.due })}
            onMouseDown={(e) => e.preventDefault()}
            className={cn(chip(params.due), !!counts?.follow_ups_due && !params.due && "border-warn/60 text-warn")}
            title="Open applications with a follow-up today or earlier"
            data-testid="due-chip"
          >
            follow-ups due <span className="font-mono tabular-nums opacity-70">{counts?.follow_ups_due ?? ""}</span>
          </button>
          <label className="flex items-center gap-1.5 text-xs text-fg-muted">
            Applied from
            <input
              type="date"
              value={params.from ?? ""}
              onChange={(e) => update({ from: e.target.value || undefined })}
              className={date}
            />
          </label>
          <label className="flex items-center gap-1.5 text-xs text-fg-muted">
            to
            <input
              type="date"
              value={params.to ?? ""}
              onChange={(e) => update({ to: e.target.value || undefined })}
              className={date}
            />
          </label>
        </>
      )}
      <input
        ref={ref}
        type="search"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Search title or company  /"
        aria-label="Search applications"
        className="ml-auto h-6 w-56 rounded border border-border bg-bg px-2 text-xs placeholder:text-fg-muted max-sm:order-first max-sm:w-full"
      />
      {isAppFiltered(params) && (
        <Button size="sm" variant="ghost" onClick={() => update(NO_APP_FILTERS)}>
          Clear
        </Button>
      )}
    </div>
  );
});

/** Applications on a phone: one card each; tapping one opens its detail. */
function AppCards({ apps, onOpen }: { apps: ApplicationListItem[]; onOpen: (id: string) => void }) {
  return (
    <ul className="divide-y divide-border" data-testid="application-cards">
      {apps.map((a) => {
        const closed = a.status === "rejected" || a.status === "withdrawn";
        return (
          <li key={a.id} data-application-id={a.id}>
            <button
              type="button"
              onClick={() => onOpen(a.id)}
              className={cn("grid w-full gap-0.5 px-4 py-2 text-left", closed && "text-fg-muted")}
            >
              <span className="flex items-center gap-2">
                <StatusBadge status={a.status} />
                <span className="font-mono text-xs text-fg-muted">applied {shortDate(a.applied_at)}</span>
                {a.follow_up_on && (
                  <span
                    className={cn("ml-auto font-mono text-xs", a.follow_up_due ? "text-warn" : "text-fg-muted")}
                    data-testid="follow-up"
                  >
                    {a.follow_up_due ? "● " : ""}follow up {relativeDay(a.follow_up_on)}
                  </span>
                )}
              </span>
              <span className="font-medium">{a.title}</span>
              <span className="text-xs text-fg-muted">
                {a.company}
                {a.channel ? ` · ${a.channel}` : ""} · sent r{a.revision}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

type TableProps = {
  apps: ApplicationListItem[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onOpen: (a: ApplicationListItem) => void;
  sort: ApplicationSort;
  order: "asc" | "desc";
  onSort: (s: ApplicationSort) => void;
};

function AppTable({ apps, selectedId, onSelect, onOpen, sort, order, onSort }: TableProps) {
  const selectedRow = useRef<HTMLTableRowElement>(null);
  // Braces, not an arrow expression: newer Chromium returns a Promise from scrollIntoView,
  // and React would call that as the effect's cleanup ("u is not a function").
  useEffect(() => {
    selectedRow.current?.scrollIntoView({ block: "nearest" });
  }, [selectedId]);

  const sortable = (key: ApplicationSort, label: string) => (
    <Th aria-sort={sort === key ? (order === "asc" ? "ascending" : "descending") : "none"}>
      <button
        type="button"
        onClick={() => onSort(key)}
        onMouseDown={(e) => e.preventDefault()}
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
          <Th className="w-full">Title</Th>
          {sortable("company", "Company")}
          <Th>Channel</Th>
          {sortable("applied_at", "Applied")}
          {sortable("status_changed_at", "Changed")}
          {sortable("follow_up_on", "Follow-up")}
          <Th className="text-right" title="Revision sent">
            Rev.
          </Th>
        </tr>
      </THead>
      <TBody>
        {apps.map((a) => {
          const selected = a.id === selectedId;
          const closed = a.status === "rejected" || a.status === "withdrawn";
          const link = a.applied_url ?? a.source_url;
          return (
            <Tr
              key={a.id}
              ref={selected ? selectedRow : undefined}
              selected={selected}
              data-application-id={a.id}
              onClick={() => onSelect(a.id)}
              onDoubleClick={() => onOpen(a)}
              className={cn("cursor-default", closed && "text-fg-muted")}
            >
              <Td>
                <StatusBadge status={a.status} />
              </Td>
              <Td className="max-w-0" title={a.title}>
                <div className="flex items-baseline">
                  <span className="truncate">{a.title}</span>
                  {link && (
                    <a
                      href={link}
                      target="_blank"
                      rel="noreferrer"
                      onClick={(e) => e.stopPropagation()}
                      className="ml-1.5 shrink-0 text-fg-muted hover:text-fg"
                      title={a.applied_url ? "Where you applied" : "Original posting"}
                      aria-label={`${a.applied_url ? "Where you applied" : "Original posting"}: ${a.title}`}
                    >
                      ↗
                    </a>
                  )}
                </div>
              </Td>
              <Td className="max-w-48 truncate" title={a.company}>
                {a.company}
              </Td>
              <Td className="max-w-32 truncate text-fg-muted">{a.channel ?? ""}</Td>
              <Td className="font-mono text-xs text-fg-muted">{shortDate(a.applied_at)}</Td>
              <Td className="font-mono text-xs text-fg-muted">{shortDate(a.status_changed_at)}</Td>
              <Td
                className={cn("font-mono text-xs", a.follow_up_due ? "text-warn" : "text-fg-muted")}
                title={a.follow_up_on ? relativeDay(a.follow_up_on) : undefined}
                data-testid="follow-up"
              >
                {a.follow_up_on ? `${a.follow_up_due ? "● " : ""}${a.follow_up_on}` : ""}
              </Td>
              <Td className="text-right font-mono text-xs text-fg-muted">r{a.revision}</Td>
            </Tr>
          );
        })}
      </TBody>
    </Table>
  );
}
