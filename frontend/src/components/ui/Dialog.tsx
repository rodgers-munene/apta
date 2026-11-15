"use client";

import { useEffect, useRef, type ReactNode } from "react";

import { cn } from "./cn";

// Native <dialog>: focus trapping, Esc to close and the backdrop come free.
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
    if (open && !el.open) el.showModal();
    if (!open && el.open) el.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-label={title}
      onClose={onClose}
      onClick={(e) => e.target === ref.current && onClose()} // backdrop click
      className={cn(
        "m-auto w-[32rem] max-w-[calc(100vw-2rem)] rounded-lg border border-border bg-bg p-0 text-fg shadow-xl",
        "backdrop:bg-black/40",
        className,
      )}
    >
      {open && (
        <div className="p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold">{title}</h2>
            <button type="button" onClick={onClose} aria-label="Close" className="text-fg-muted hover:text-fg">
              ✕
            </button>
          </div>
          {children}
        </div>
      )}
    </dialog>
  );
}
