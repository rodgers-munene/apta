import { forwardRef, type ButtonHTMLAttributes } from "react";

import { cn } from "./cn";

type Variant = "default" | "primary" | "danger" | "ghost";
type Size = "sm" | "md";

const variants: Record<Variant, string> = {
  default: "border border-border bg-bg-subtle hover:bg-border/40",
  primary: "border border-accent bg-accent text-white hover:opacity-90",
  danger: "border border-border bg-bg-subtle text-danger hover:border-danger",
  ghost: "border border-transparent hover:bg-bg-subtle",
};

const sizes: Record<Size, string> = {
  sm: "h-6 px-2 text-xs",
  md: "h-7 px-3",
};

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: Size };

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "default", size = "md", className, type = "button", ...props },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md font-medium whitespace-nowrap transition-colors",
        "disabled:pointer-events-none disabled:opacity-50",
        variants[variant],
        sizes[size],
        className,
      )}
      {...props}
    />
  );
});
