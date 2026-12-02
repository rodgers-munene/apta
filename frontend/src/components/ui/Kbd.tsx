"use client";

import { useSyncExternalStore } from "react";

import { cn } from "./cn";

const detectMac = () => /Mac|iPhone|iPad/.test(navigator.platform);
const noop = () => () => {};
/** True on Apple platforms. False during SSR, so the first render matches the server. */
export const useIsMac = () => useSyncExternalStore(noop, detectMac, () => false);

const labels: Record<string, string> = {
  mod: "Ctrl",
  shift: "Shift",
  alt: "Alt",
  enter: "Enter",
  escape: "Esc",
  arrowup: "↑",
  arrowdown: "↓",
  " ": "Space",
};

const macLabels: Record<string, string> = { mod: "⌘", shift: "⇧", alt: "⌥", enter: "↵" };

/** Display label for one key of a combo such as "mod+enter". */
export function keyLabel(key: string, mac = false): string {
  const k = key.toLowerCase();
  return (mac && macLabels[k]) || labels[k] || (key.length === 1 ? key : key[0].toUpperCase() + key.slice(1));
}

/** A keyboard key, or a combo: <Kbd keys="mod+enter" />. Use `inverse` on a primary (accent) button. */
export function Kbd({ keys, className, inverse }: { keys: string; className?: string; inverse?: boolean }) {
  const mac = useIsMac();
  const parts = keys === "+" ? ["+"] : keys.split("+");
  return (
    // Phones have no keyboard: the key hints disappear there.
    <span className={cn("inline-flex items-center gap-0.5 max-sm:hidden", className)}>
      {parts.map((p, i) => (
        <kbd
          key={i}
          className={cn(
            "min-w-[1.25rem] rounded border px-1 text-center font-mono text-[11px] leading-[1.125rem]",
            inverse ? "border-white/40 bg-white/15 text-white" : "border-border bg-bg-subtle text-fg-muted",
          )}
        >
          {keyLabel(p, mac)}
        </kbd>
      ))}
    </span>
  );
}
