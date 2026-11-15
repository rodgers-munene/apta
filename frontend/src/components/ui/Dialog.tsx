"use client";

import { useEffect, useRef, type ReactNode } from "react";

import { cn } from "./cn";

// Native <dialog>: Esc to close, the backdrop and inert page content come free.
// Mark the field that should take focus on open with data-autofocus. Pass a width
// class (e.g. "w-[40rem]") to override the default.
export function Dialog({
  open,
  onClose,
  title,
  children,
  className,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
  className?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open && !el.open) {
      el.showModal();
      // showModal() focuses the first focusable element; prefer the one marked
      // data-autofocus (React's autoFocus runs before the dialog is shown).
      el.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    }
    if (!open && el.open) el.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-label={title}
      onClose={onClose}
      onClick={(e) => e.target === ref.current && onClose()} // backdrop click
      className={cn(
        "m-auto max-w-[calc(100vw-2rem)] rounded-lg border border-border bg-bg p-0 text-fg shadow-xl",
        "backdrop:bg-black/40",
        className?.includes("w-[") ? className : cn("w-[32rem]", className),
      )}
    >
      {open && (
        <div className="p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold">{title}</h2>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close"
              tabIndex={-1} // Esc closes; keep Tab for the content
              className="text-fg-muted hover:text-fg"
            >
              ✕
            </button>
          </div>
          {children}
        </div>
      )}
    </dialog>
  );
}
