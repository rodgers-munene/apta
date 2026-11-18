import { forwardRef, type HTMLAttributes, type TdHTMLAttributes, type ThHTMLAttributes } from "react";

import { cn } from "./cn";

// Dense table primitives. Rows are 28px; selection is a prop so keyboard
// navigation (Day 12) and mouse hover look the same.

export function Table({ className, ...props }: HTMLAttributes<HTMLTableElement>) {
  return <table className={cn("w-full border-collapse text-left tabular-nums", className)} {...props} />;
}

export function THead({ className, ...props }: HTMLAttributes<HTMLTableSectionElement>) {
  return <thead className={cn("sticky top-0 z-10 bg-bg", className)} {...props} />;
}

export function TBody(props: HTMLAttributes<HTMLTableSectionElement>) {
  return <tbody {...props} />;
}

export const Tr = forwardRef<HTMLTableRowElement, HTMLAttributes<HTMLTableRowElement> & { selected?: boolean }>(
  function Tr({ selected, className, ...props }, ref) {
    return (
      <tr
        ref={ref}
        aria-selected={selected}
        className={cn(
          "h-7 border-b border-border transition-[background-color,box-shadow] duration-150 ease-out",
          selected
            ? "bg-accent/10 shadow-[inset_2px_0_0_var(--accent)]"
            : "shadow-[inset_0_0_0_var(--accent)] hover:bg-bg-subtle",
          className,
        )}
        {...props}
      />
    );
  },
);

export function Th({ className, ...props }: ThHTMLAttributes<HTMLTableCellElement>) {
  return (
    <th
      className={cn(
        "h-7 border-b border-border px-2 font-mono text-[10.5px] font-medium tracking-wider whitespace-nowrap text-fg-muted uppercase",
        className,
      )}
      {...props}
    />
  );
}

export function Td({ className, ...props }: TdHTMLAttributes<HTMLTableCellElement>) {
  return <td className={cn("px-2 whitespace-nowrap", className)} {...props} />;
}
