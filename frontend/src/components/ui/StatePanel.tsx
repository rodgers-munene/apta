import type { ReactNode } from "react";

import { cn } from "./cn";

type Tone = "muted" | "danger";

/**
 * A view's empty, loading or error state: a short title, an optional hint and
 * actions. Errors are announced (role="alert"); loading is a polite status.
 */
export function StatePanel({
  title,
  children,
  actions,
  tone = "muted",
  loading = false,
  className,
}: {
  title: ReactNode;
  children?: ReactNode;
  actions?: ReactNode;
  tone?: Tone;
  loading?: boolean;
  className?: string;
}) {
  return (
    <div
      role={tone === "danger" ? "alert" : "status"}
      aria-busy={loading || undefined}
      data-state={loading ? "loading" : tone === "danger" ? "error" : "empty"}
      className={cn("grid max-w-xl gap-1.5 p-4", className)}
    >
      <p className={cn("font-medium", tone === "danger" ? "text-danger" : "text-fg-muted")}>
        {loading && (
          <span aria-hidden className="mr-2 inline-block animate-pulse">
            ●
          </span>
        )}
        {title}
      </p>
      {children && <div className="text-xs text-fg-muted">{children}</div>}
      {actions && <div className="mt-1 flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}
