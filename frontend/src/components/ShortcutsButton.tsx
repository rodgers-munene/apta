"use client";

import { Kbd } from "@/components/ui";
import { useCheatSheet } from "@/lib/hotkeys";

export function ShortcutsButton() {
  const setOpen = useCheatSheet();
  return (
    <button
      type="button"
      onClick={() => setOpen(true)}
      className="ml-auto flex items-center gap-1.5 text-xs text-fg-muted hover:text-fg"
    >
      Shortcuts <Kbd keys="?" />
    </button>
  );
}
