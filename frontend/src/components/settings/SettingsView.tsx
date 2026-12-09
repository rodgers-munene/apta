"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Button, cn, Kbd, StatePanel, useToast } from "@/components/ui";
import { ApiError, isUnreachable } from "@/lib/api";
import { useHotkeys } from "@/lib/hotkeys";
import { useMe, useSaveSettings, useSettings } from "@/lib/queries";
import type { SettingsRead, SettingsValues } from "@/lib/types";

import { CvSection } from "./cv/CvSection";
import { buildPatch, clone, FormProvider, same, serverErrors, setPath, validate, type Group } from "./form";
import {
  AlertsSection,
  AutoTailorSection,
  CompaniesSection,
  ConnectionsSection,
  ResumeSection,
  ScheduleSection,
  SearchSection,
  SourcesSection,
} from "./sections";
import { PeopleSection } from "./PeopleSection";

const SECTIONS = [
  { id: "schedule", label: "Schedule", group: "schedule", View: ScheduleSection },
  { id: "sources", label: "Sources", group: "ingestion", View: SourcesSection },
  { id: "search", label: "Search preferences", group: "search", View: SearchSection },
  { id: "companies", label: "Companies", group: "companies", View: CompaniesSection },
  { id: "auto-tailor", label: "Auto-tailor", group: "auto_tailor", View: AutoTailorSection },
  { id: "alerts", label: "Alert emails", group: "alerts", View: AlertsSection },
  // Rendered separately (always mounted, so edits survive switching sections).
  { id: "cv", label: "Master CV", group: null, View: () => null },
  { id: "resume", label: "Resume output", group: "resume", View: ResumeSection },
  { id: "connections", label: "Connections", group: null, View: ConnectionsSection },
  // Admins only (see `shown` below).
  { id: "people", label: "People", group: null, View: PeopleSection },
] as const satisfies readonly { id: string; label: string; group: Group | null; View: () => React.ReactNode }[];

type SectionId = (typeof SECTIONS)[number]["id"];

/** The section an error path ("search.weights.skills") belongs to. */
const sectionOf = (path: string): SectionId | undefined =>
  SECTIONS.find((s) => s.group && path.split(".")[0] === s.group)?.id;

/**
 * The Settings page: sections on the left, the form on the right. One draft covers
 * every section, so switching sections keeps unsaved edits; mod+s saves them all.
 */
export function SettingsView() {
  const settings = useSettings();
  if (settings.isPending) return <StatePanel loading title="Loading settings…" />;
  if (settings.isError)
    return (
      <StatePanel
        tone="danger"
        title="Couldn't load settings."
        actions={<Button onClick={() => void settings.refetch()}>Retry</Button>}
      >
        {isUnreachable(settings.error) ? "The API isn't responding." : settings.error.message}
      </StatePanel>
    );
  return <SettingsForm saved={settings.data} />;
}

function SettingsForm({ saved }: { saved: SettingsRead }) {
  const toast = useToast();
  const save = useSaveSettings();
  const [draft, setDraft] = useState<SettingsValues>(() => clone(saved.values));
  const [server, setServer] = useState<Record<string, string>>({});
  const [section, setSection] = useState<SectionId>("schedule");
  const [tried, setTried] = useState(false);
  const [cvDirty, setCvDirty] = useState(false);
  const cvSave = useRef<(() => void) | null>(null);
  const isAdmin = useMe().data?.is_admin ?? false;
  const shown = useMemo(() => SECTIONS.filter((s) => s.id !== "people" || isAdmin), [isAdmin]);

  // The section in the URL hash, so a reload or a link lands on it.
  useEffect(() => {
    const fromHash = () => {
      const h = window.location.hash.slice(1);
      if (SECTIONS.some((s) => s.id === h)) setSection(h as SectionId);
    };
    fromHash();
    window.addEventListener("hashchange", fromHash);
    return () => window.removeEventListener("hashchange", fromHash);
  }, []);
  const go = useCallback((id: SectionId) => {
    setSection(id);
    window.history.replaceState(null, "", `#${id}`);
  }, []);

  const local = useMemo(() => validate(draft), [draft]);
  // Client errors show once a save was tried, or as soon as a field has one.
  const errors = useMemo(() => ({ ...server, ...local }), [server, local]);
  const dirtyGroups = useMemo(
    () => new Set(SECTIONS.flatMap((s) => (s.group && !same(draft[s.group], saved.values[s.group]) ? [s.group] : []))),
    [draft, saved.values],
  );
  const dirty = dirtyGroups.size > 0;

  const set = useCallback((path: string, value: unknown) => {
    setDraft((d) => setPath(d, path, value));
    setServer((e) => {
      if (!Object.keys(e).some((k) => k === path || k.startsWith(path + "."))) return e;
      return Object.fromEntries(Object.entries(e).filter(([k]) => k !== path && !k.startsWith(path + ".")));
    });
  }, []);

  const doSave = useCallback(() => {
    if (!dirty || save.isPending) return;
    setTried(true);
    const bad = Object.keys(local);
    if (bad.length) {
      const where = sectionOf(bad[0]);
      if (where) go(where);
      toast(`Not saved: ${bad.length} field${bad.length > 1 ? "s need" : " needs"} fixing.`, "error");
      return;
    }
    save.mutate(buildPatch(draft, saved), {
      onSuccess: (data) => {
        setDraft(clone(data.values));
        setServer({});
        setTried(false);
        toast("Settings saved", "ok");
      },
      onError: (e) => {
        const errs = e instanceof ApiError && e.status === 422 ? serverErrors(e.detail) : {};
        setServer(errs);
        const first = Object.keys(errs)[0];
        const where = first && sectionOf(first);
        if (where) go(where);
        toast(`Not saved: ${e.message}`, "error");
      },
    });
  }, [dirty, save, local, draft, saved, go, toast]);

  const discard = () => {
    setDraft(clone(saved.values));
    setServer({});
    setTried(false);
  };

  const found = shown.findIndex((s) => s.id === section);
  const idx = found < 0 ? 0 : found;
  useHotkeys(
    [
      {
        keys: "mod+s",
        description: "Save settings (or the CV edit)",
        group: "Settings",
        allowInInputs: true,
        handler: () => (section === "cv" ? cvSave.current?.() : doSave()),
      },
      {
        keys: "j",
        description: "Next section",
        group: "Settings",
        handler: () => go(shown[Math.min(idx + 1, shown.length - 1)].id),
      },
      {
        keys: "k",
        description: "Previous section",
        group: "Settings",
        handler: () => go(shown[Math.max(idx - 1, 0)].id),
      },
    ],
    [],
  );

  useLeaveGuard(dirty || cvDirty);

  const current = shown[idx];
  const View = current.View;
  // Errors not tied to a field this form shows (unexpected 422 shapes).
  const stray = Object.entries(server).filter(([k]) => !sectionOf(k));
  const shownErrors = tried ? errors : { ...server, ...pickTouched(local, draft, saved.values) };

  return (
    <div className="flex h-full flex-col">
      <div className="flex min-h-9 shrink-0 flex-wrap items-center gap-x-3 border-b border-border px-4 max-sm:py-1">
        <h1 className="text-sm font-semibold">Settings</h1>
        <span className="text-fg-muted max-sm:order-last max-sm:w-full" data-testid="save-state">
          {save.isPending
            ? "Saving…"
            : dirty
              ? `Unsaved changes: ${SECTIONS.filter((s) => s.group && dirtyGroups.has(s.group))
                  .map((s) => s.label)
                  .join(", ")}`
              : "All changes saved"}
        </span>
        <div className="ml-auto flex items-center gap-2">
          <Button size="sm" variant="ghost" disabled={!dirty || save.isPending} onClick={discard}>
            Discard
          </Button>
          <Button size="sm" variant="primary" disabled={!dirty || save.isPending} onClick={doSave}>
            Save <Kbd keys="mod+s" inverse className="ml-1" />
          </Button>
        </div>
      </div>

      {(saved.warnings.length > 0 || stray.length > 0) && (
        <div role="alert" className="border-b border-border px-4 py-2 text-xs text-warn">
          {saved.warnings.map((w) => (
            <p key={w}>{w}</p>
          ))}
          {stray.map(([k, msg]) => (
            <p key={k} className="text-danger">
              {k === "_" ? msg : `${k}: ${msg}`}
            </p>
          ))}
        </div>
      )}

      <div className="flex min-h-0 flex-1 max-sm:flex-col">
        <nav
          aria-label="Settings sections"
          data-scroll-x
          className="w-48 shrink-0 overflow-auto border-r border-border py-2 max-sm:w-full max-sm:border-r-0 max-sm:border-b max-sm:py-0"
        >
          <ul className="max-sm:flex">
            {shown.map((s) => {
              const changed = !!s.group && dirtyGroups.has(s.group);
              const bad = !!s.group && Object.keys(shownErrors).some((k) => sectionOf(k) === s.id);
              return (
                <li key={s.id} className="max-sm:shrink-0">
                  <a
                    href={`#${s.id}`}
                    onClick={(e) => {
                      e.preventDefault();
                      go(s.id);
                    }}
                    aria-current={s.id === current.id ? "page" : undefined}
                    data-section={s.id}
                    className={cn(
                      "touch flex items-center gap-2 px-4 py-1 whitespace-nowrap hover:bg-bg-subtle",
                      s.id === current.id ? "bg-bg-subtle font-medium text-fg" : "text-fg-muted",
                    )}
                  >
                    {s.label}
                    {s.id === "cv" && cvDirty && (
                      <span
                        className="ml-auto h-1.5 w-1.5 rounded-full bg-accent"
                        aria-label="unsaved changes"
                        data-testid="dirty"
                      />
                    )}
                    {bad ? (
                      <span className="ml-auto text-xs text-danger" aria-label="has errors">
                        !
                      </span>
                    ) : (
                      changed && (
                        <span
                          className="ml-auto h-1.5 w-1.5 rounded-full bg-accent"
                          aria-label="unsaved changes"
                          data-testid="dirty"
                        />
                      )
                    )}
                  </a>
                </li>
              );
            })}
          </ul>
        </nav>
        <div className="min-w-0 flex-1 overflow-auto">
          {current.id !== "cv" && (
            <FormProvider value={{ draft, saved, errors: shownErrors, set }}>
              <View />
            </FormProvider>
          )}
          <div hidden={current.id !== "cv"}>
            <CvSection onDirty={setCvDirty} saveRef={cvSave} />
          </div>
        </div>
      </div>
    </div>
  );
}

/** Client-side errors only for fields that were edited, so a fresh page isn't all red. */
function pickTouched(errors: Record<string, string>, draft: SettingsValues, values: SettingsValues) {
  return Object.fromEntries(
    Object.entries(errors).filter(([path]) => {
      const get = (o: unknown) =>
        path.split(".").reduce<unknown>((x, k) => (x == null ? undefined : (x as Record<string, unknown>)[k]), o);
      return !same(get(draft), get(values));
    }),
  );
}

/** Ask before leaving with unsaved changes: closing the tab, or an in-app link. */
function useLeaveGuard(dirty: boolean) {
  const ref = useRef(dirty);
  ref.current = dirty;
  useEffect(() => {
    const onUnload = (e: BeforeUnloadEvent) => {
      if (!ref.current) return;
      e.preventDefault();
      e.returnValue = "";
    };
    // Next's <Link> navigates on click; catch it first (capture phase).
    const onClick = (e: MouseEvent) => {
      if (!ref.current || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey) return;
      const a = (e.target as HTMLElement | null)?.closest?.("a[href]");
      if (!(a instanceof HTMLAnchorElement) || a.target === "_blank") return;
      const url = new URL(a.href, window.location.href);
      if (url.origin !== window.location.origin || url.pathname === window.location.pathname) return;
      if (!window.confirm("You have unsaved changes. Leave without saving?")) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    window.addEventListener("beforeunload", onUnload);
    document.addEventListener("click", onClick, true);
    return () => {
      window.removeEventListener("beforeunload", onUnload);
      document.removeEventListener("click", onClick, true);
    };
  }, []);
}
