"use client";

import { notifyManager, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";

import { cn, Spinner } from "@/components/ui";
import { keys } from "@/lib/queries";

type Activity = { fetching: number; mutating: number; tailoring: number; ingesting: boolean; fault: boolean };

/**
 * What the machine is doing, read from the query cache: no requests of its own.
 * Encoded as a string so useSyncExternalStore only re-renders when it changes.
 */
function snapshot(qc: QueryClient): string {
  const tailoring = new Set<string>();
  for (const q of qc.getQueryCache().findAll({ queryKey: keys.jobs })) {
    const d = q.state.data as { id?: string; status?: string; items?: { id: string; status: string }[] } | undefined;
    if (d?.status === "analyzing" && d.id) tailoring.add(d.id);
    for (const j of d?.items ?? []) if (j.status === "analyzing") tailoring.add(j.id);
  }
  const ingesting = qc
    .getQueryCache()
    .findAll({ queryKey: keys.ingestRuns })
    .some((q) => (q.state.data as { finished_at: string | null }[] | undefined)?.some((r) => !r.finished_at));
  const fault = qc
    .getQueryCache()
    .getAll()
    .some((q) => q.state.status === "error" && q.state.fetchStatus === "idle");
  return [qc.isFetching(), qc.isMutating(), tailoring.size, +ingesting, +fault].join("|");
}

function useActivity(): Activity {
  const qc = useQueryClient();
  const subscribe = useCallback(
    (cb: () => void) => {
      // Batched like useIsFetching: a component creating a query while it renders
      // notifies the cache synchronously, and this header mustn't update mid-render.
      const onChange = notifyManager.batchCalls(cb);
      const a = qc.getQueryCache().subscribe(onChange);
      const b = qc.getMutationCache().subscribe(onChange);
      return () => {
        a();
        b();
      };
    },
    [qc],
  );
  const s = useSyncExternalStore(
    subscribe,
    () => snapshot(qc),
    () => "0|0|0|0|0",
  );
  const [fetching, mutating, tailoring, ingesting, fault] = s.split("|").map(Number);
  return { fetching, mutating, tailoring, ingesting: !!ingesting, fault: !!fault };
}

/** A thin indeterminate rail along the bottom of the header while anything is in flight. */
export function ActivityRail() {
  const a = useActivity();
  const busy = a.fetching + a.mutating > 0 || a.tailoring > 0 || a.ingesting;
  return (
    <div
      aria-hidden
      data-busy={busy || undefined}
      className={cn(
        "pointer-events-none absolute inset-x-0 bottom-[-1px] h-[2px] overflow-hidden transition-opacity duration-300",
        busy ? "apta-rail opacity-100" : "opacity-0",
      )}
    />
  );
}

function Clock() {
  const [now, setNow] = useState<Date | null>(null);
  useEffect(() => {
    setNow(new Date());
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  if (!now) return <span className="w-[8ch]" />;
  const [h, m, s] = [now.getHours(), now.getMinutes(), now.getSeconds()].map((n) => String(n).padStart(2, "0"));
  return (
    <span className="w-[8ch] text-fg-muted tabular-nums">
      {h}
      <span className="apta-blink">:</span>
      {m}:{s}
    </span>
  );
}

/** A readout in the header: idle, syncing, tailoring, ingesting or a fault, and a live clock. */
export function SystemStatus() {
  const a = useActivity();
  const [label, tone, spin] = a.ingesting
    ? ["ingesting", "text-accent", true]
    : a.tailoring
      ? [`tailoring ${a.tailoring}`, "text-warn", true]
      : a.mutating
        ? ["writing", "text-accent", true]
        : a.fetching
          ? [`sync ${a.fetching}`, "text-accent", true]
          : a.fault
            ? ["fault", "text-danger", false]
            : ["idle", "text-ok", false];
  return (
    <div
      aria-hidden
      data-testid="system-status"
      className="ml-auto flex items-center gap-3 font-mono max-sm:hidden text-[11px] tracking-wider uppercase"
    >
      <span className={cn("flex w-[17ch] items-center gap-1.5 whitespace-nowrap", tone)}>
        {spin ? (
          <Spinner className="text-current" />
        ) : (
          <span className="w-[1ch] text-center">{a.fault ? "▲" : "●"}</span>
        )}
        {label}
      </span>
      <span className="text-border">│</span>
      <Clock />
    </div>
  );
}
