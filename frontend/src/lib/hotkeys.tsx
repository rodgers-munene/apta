"use client";

// App-wide keyboard shortcuts.
//
//   useHotkeys([{ keys: "j", description: "Next job", group: "Queue", handler: next }]);
//
// One keydown listener on window serves every binding. Bindings registered by
// components mounted later (a page, then a panel inside it) win over earlier ones,
// so a screen can override a global key while it's mounted. Every binding with a
// description is listed in the `?` cheat sheet.
//
// Combos: "j", "?", "[", "mod+enter" (⌘ on macOS, Ctrl elsewhere), "shift+x", "alt+n".
// Keystrokes typed into inputs, textareas, selects and contenteditable elements are
// ignored unless the binding sets `allowInInputs`, and plain Enter/Space on a focused
// button or link is left to that control. While a modal <dialog> is open,
// only bindings with `allowInDialog` fire.
import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import { Dialog, Kbd } from "@/components/ui";

export type Hotkey = {
  /** A combo, or several alternatives: "j" or ["j", "arrowdown"]. */
  keys: string | string[];
  handler: (e: KeyboardEvent) => void;
  /** Shown in the cheat sheet; bindings without one are hidden there. */
  description?: string;
  group?: string;
  allowInInputs?: boolean;
  allowInDialog?: boolean;
  /** Default true. */
  enabled?: boolean;
};

type Combo = { key: string; mod: boolean; shift: boolean; alt: boolean };

export function parseCombo(combo: string): Combo {
  const parts = combo === "+" ? ["+"] : combo.toLowerCase().split("+");
  const key = parts.pop()!;
  return { key, mod: parts.includes("mod"), shift: parts.includes("shift"), alt: parts.includes("alt") };
}

/** Keys whose character already depends on Shift ("?", "[", "{"): Shift isn't compared for them. */
const isSymbol = (key: string) => key.length === 1 && !/[a-z0-9]/.test(key);

export function matches(e: KeyboardEvent, combo: Combo): boolean {
  if (e.key.toLowerCase() !== combo.key) return false;
  if ((e.metaKey || e.ctrlKey) !== combo.mod) return false;
  if (e.altKey !== combo.alt) return false;
  return isSymbol(combo.key) || e.shiftKey === combo.shift;
}

function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  if (target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement) return true;
  if (target instanceof HTMLInputElement) {
    // Checkboxes and buttons don't take text.
    return !["checkbox", "radio", "button", "submit", "reset", "range", "color"].includes(target.type);
  }
  return false;
}

/** Plain Enter/Space on a focused button or link is that control's own action. */
function isControlActivation(e: KeyboardEvent): boolean {
  if (e.metaKey || e.ctrlKey || e.altKey) return false;
  if (e.key !== "Enter" && e.key !== " ") return false;
  return e.target instanceof HTMLElement && !!e.target.closest("button, a[href], summary, [role=button]");
}

// --- registry ------------------------------------------------------------------------

type Entry = { id: number; get: () => Hotkey[] };

class Registry {
  private entries: Entry[] = [];
  private listeners = new Set<() => void>();
  private nextId = 0;
  /** Snapshot for the cheat sheet; replaced whenever the bindings change. */
  snapshot: Hotkey[] = [];

  add(get: () => Hotkey[]): () => void {
    const entry = { id: ++this.nextId, get };
    this.entries.push(entry);
    this.changed();
    return () => {
      this.entries = this.entries.filter((e) => e !== entry);
      this.changed();
    };
  }

  changed() {
    this.snapshot = this.entries.flatMap((e) => e.get());
    this.listeners.forEach((l) => l());
  }

  subscribe = (l: () => void) => {
    this.listeners.add(l);
    return () => this.listeners.delete(l);
  };

  dispatch(e: KeyboardEvent) {
    if (e.defaultPrevented || e.isComposing || isControlActivation(e)) return;
    const typing = isTyping(e.target);
    const inDialog = !!document.querySelector("dialog[open]");
    // Latest registration first.
    for (let i = this.entries.length - 1; i >= 0; i--) {
      for (const hk of this.entries[i].get()) {
        if (hk.enabled === false) continue;
        if (typing && !hk.allowInInputs) continue;
        if (inDialog && !hk.allowInDialog) continue;
        const combos = Array.isArray(hk.keys) ? hk.keys : [hk.keys];
        if (combos.some((c) => matches(e, parseCombo(c)))) {
          e.preventDefault();
          hk.handler(e);
          return;
        }
      }
    }
  }
}

const RegistryContext = createContext<Registry | null>(null);

function useRegistry(): Registry {
  const r = useContext(RegistryContext);
  if (!r) throw new Error("useHotkeys must be used inside <HotkeysProvider>");
  return r;
}

/**
 * Register shortcuts while the calling component is mounted. Handlers may change on
 * every render; the latest ones run. The cheat sheet refreshes when `deps` change
 * (pass what `enabled` or `description` depend on).
 */
export function useHotkeys(hotkeys: Hotkey[], deps: unknown[] = []) {
  const registry = useRegistry();
  const ref = useRef(hotkeys);
  ref.current = hotkeys;

  useEffect(() => registry.add(() => ref.current), [registry]);

  useEffect(() => {
    registry.changed();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
}

// --- provider + cheat sheet -----------------------------------------------------------

const CheatSheetContext = createContext<(open: boolean) => void>(() => {});

/** Open or close the `?` overlay from a button. */
export const useCheatSheet = () => useContext(CheatSheetContext);

export function HotkeysProvider({ children }: { children: ReactNode }) {
  const registry = useMemo(() => new Registry(), []);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => registry.dispatch(e);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [registry]);

  return (
    <RegistryContext.Provider value={registry}>
      <CheatSheetContext.Provider value={setOpen}>
        <GlobalHotkeys toggle={() => setOpen((o) => !o)} />
        {children}
        <CheatSheet registry={registry} open={open} onClose={() => setOpen(false)} />
      </CheatSheetContext.Provider>
    </RegistryContext.Provider>
  );
}

function GlobalHotkeys({ toggle }: { toggle: () => void }) {
  useHotkeys([
    { keys: "?", description: "Show keyboard shortcuts", group: "General", handler: toggle, allowInDialog: true },
  ]);
  return null;
}

function CheatSheet({ registry, open, onClose }: { registry: Registry; open: boolean; onClose: () => void }) {
  const all = useSyncExternalStore(
    registry.subscribe,
    () => registry.snapshot,
    () => registry.snapshot,
  );

  const groups = useMemo(() => {
    // Latest registration wins, as in dispatch: list each combo once.
    const seen = new Set<string>();
    const kept: Hotkey[] = [];
    for (const hk of [...all].reverse()) {
      if (!hk.description || hk.enabled === false) continue;
      const combos = Array.isArray(hk.keys) ? hk.keys : [hk.keys];
      if (combos.every((c) => seen.has(c))) continue;
      combos.forEach((c) => seen.add(c));
      kept.unshift(hk);
    }
    const out = new Map<string, Hotkey[]>();
    for (const hk of kept) out.set(hk.group ?? "General", [...(out.get(hk.group ?? "General") ?? []), hk]);
    // Registration order, General last.
    return [...out.entries()].sort(([a], [b]) => Number(a === "General") - Number(b === "General"));
  }, [all]);

  return (
    <Dialog open={open} onClose={onClose} title="Keyboard shortcuts">
      <div className="grid gap-4">
        {groups.map(([group, hks]) => (
          <section key={group}>
            <h3 className="mb-1 text-xs font-medium text-fg-muted">{group}</h3>
            <ul className="grid gap-1">
              {hks.map((hk, i) => (
                <li key={i} className="flex items-center justify-between gap-4">
                  <span>{hk.description}</span>
                  <span className="flex gap-1">
                    {(Array.isArray(hk.keys) ? hk.keys : [hk.keys]).map((k) => (
                      <Kbd key={k} keys={k} />
                    ))}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </Dialog>
  );
}
