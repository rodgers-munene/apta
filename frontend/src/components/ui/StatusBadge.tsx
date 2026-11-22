import type { ApplicationStatus, DraftStatus, JobStatus } from "@/lib/types";

import { cn } from "./cn";

type Status = JobStatus | DraftStatus | ApplicationStatus;

const styles: Record<Status, string> = {
  queued: "text-fg-muted border-border",
  analyzing: "text-accent border-accent/50",
  in_review: "text-warn border-warn/50",
  approved: "text-ok border-ok/50",
  rejected: "text-fg-muted border-border line-through",
  failed: "text-danger border-danger/50",
  draft: "text-warn border-warn/50",
  superseded: "text-fg-muted border-border",
  applied: "text-accent border-accent/50",
  interviewing: "text-warn border-warn/50",
  offer: "text-ok border-ok/50",
  withdrawn: "text-fg-muted border-border",
};

const labels: Partial<Record<Status, string>> = { in_review: "in review" };

export function StatusBadge({ status, className }: { status: Status; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center gap-1 rounded-full border px-2 text-[11px] font-medium whitespace-nowrap",
        styles[status],
        status === "analyzing" && "apta-scan",
        className,
      )}
    >
      {status === "analyzing" && <span className="size-1.5 animate-pulse rounded-full bg-current" aria-hidden />}
      {labels[status] ?? status}
    </span>
  );
}
