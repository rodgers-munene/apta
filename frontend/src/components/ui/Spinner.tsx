"use client";

import { useEffect, useState } from "react";

import { cn } from "./cn";

// A terminal-style spinner: a braille frame that turns, like a CLI at work.
const FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏";

export function Spinner({ className }: { className?: string }) {
  const [i, setI] = useState(0);
  useEffect(() => {
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    const t = setInterval(() => setI((n) => (n + 1) % FRAMES.length), 80);
    return () => clearInterval(t);
  }, []);
  return (
    <span aria-hidden className={cn("inline-block w-[1ch] text-center font-mono text-accent", className)}>
      {FRAMES[i]}
    </span>
  );
}
