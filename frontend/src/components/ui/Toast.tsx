"use client";

import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";

import { cn } from "./cn";

type Tone = "info" | "ok" | "error";
type Toast = { id: number; message: string; tone: Tone; at: string };
type ToastFn = (message: string, tone?: Tone) => void;

const ToastContext = createContext<ToastFn | null>(null);

const tones: Record<Tone, string> = {
  info: "border-border",
  ok: "border-ok/60",
  error: "border-danger/60 text-danger",
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const next = useRef(0);

  const dismiss = useCallback((id: number) => setToasts((ts) => ts.filter((t) => t.id !== id)), []);

  const toast = useCallback<ToastFn>(
    (message, tone = "info") => {
      const id = ++next.current;
      const at = new Date().toLocaleTimeString(undefined, { hour12: false });
      setToasts((ts) => [...ts.slice(-3), { id, message, tone, at }]);
      setTimeout(() => dismiss(id), tone === "error" ? 8000 : 4000);
    },
    [dismiss],
  );

  const value = useMemo(() => toast, [toast]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed right-4 bottom-4 z-50 flex flex-col gap-2">
        {toasts.map((t) => (
          <div
            key={t.id}
            role={t.tone === "error" ? "alert" : "status"}
            className={cn(
              "pointer-events-auto flex max-w-sm items-start gap-3 rounded-md border bg-bg px-3 py-2 shadow-lg",
              "animate-[apta-toast-in_160ms_ease-out]",
              tones[t.tone],
            )}
          >
            <span aria-hidden className="pt-px font-mono text-[11px] text-fg-muted tabular-nums">
              {t.at}
            </span>
            <span className="flex-1">{t.message}</span>
            <button
              type="button"
              onClick={() => dismiss(t.id)}
              aria-label="Dismiss"
              className="text-fg-muted hover:text-fg"
            >
              ✕
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastFn {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast must be used inside <ToastProvider>");
  return ctx;
}
