import { forwardRef, type ButtonHTMLAttributes } from "react";

import { cn } from "./cn";

type Variant = "default" | "primary" | "danger" | "ghost";
type Size = "sm" | "md";

const variants: Record<Variant, string> = {
  // A raised key: light top edge, darker bottom edge. Pressing sinks it by a pixel.
  default:
    "border border-border bg-bg-subtle hover:bg-border/40 shadow-[inset_0_1px_0_rgb(255_255_255/0.07),0_1px_0_rgb(0_0_0/0.08)] active:shadow-[inset_0_1px_2px_rgb(0_0_0/0.2)]",
  primary:
    "border border-accent bg-accent text-white hover:opacity-90 shadow-[inset_0_1px_0_rgb(255_255_255/0.25),0_1px_0_rgb(0_0_0/0.15)] active:shadow-[inset_0_1px_3px_rgb(0_0_0/0.35)]",
  danger:
    "border border-border bg-bg-subtle text-danger hover:border-danger shadow-[inset_0_1px_0_rgb(255_255_255/0.07),0_1px_0_rgb(0_0_0/0.08)] active:shadow-[inset_0_1px_2px_rgb(0_0_0/0.2)]",
  ghost: "border border-transparent hover:bg-bg-subtle active:bg-border/40",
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
        "inline-flex items-center gap-1.5 rounded-md font-medium whitespace-nowrap",
        "transition-[background-color,border-color,box-shadow,transform,opacity] duration-75 active:translate-y-px",
        "disabled:pointer-events-none disabled:opacity-50",
        variants[variant],
        sizes[size],
        className,
      )}
      {...props}
    />
  );
});
