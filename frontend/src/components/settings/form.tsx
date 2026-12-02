"use client";

// The Settings page's form state: one draft of every setting, compared with what's
// saved (dirty markers, the PATCH body) and with what a reset gives (fallback).
import { createContext, useContext, useId, useState, type ReactNode } from "react";

import { Button, cn } from "@/components/ui";
import type { SettingSource, SettingsPatch, SettingsRead, SettingsValues } from "@/lib/types";

// --- values --------------------------------------------------------------------------

/** Deep equality for JSON values. NaN equals NaN (an unparsable number stays "changed" once). */
export function same(a: unknown, b: unknown): boolean {
  if (a === b || (Number.isNaN(a) && Number.isNaN(b))) return true;
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  const ka = Object.keys(a).filter((k) => (a as Record<string, unknown>)[k] !== undefined);
  const kb = Object.keys(b).filter((k) => (b as Record<string, unknown>)[k] !== undefined);
  if (ka.length !== kb.length) return false;
  return ka.every((k) => same((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k]));
}

export const clone = <T,>(v: T): T => (v === undefined ? v : structuredClone(v));

export function getPath(obj: unknown, path: string): unknown {
  return path.split(".").reduce<unknown>((o, k) => (o == null ? undefined : (o as Record<string, unknown>)[k]), obj);
}

export function setPath<T>(obj: T, path: string, value: unknown): T {
  const [head, ...rest] = path.split(".");
  const base = (Array.isArray(obj) ? [...obj] : { ...obj }) as Record<string, unknown>;
  base[head] = rest.length ? setPath(base[head] ?? {}, rest.join("."), value) : value;
  return base as T;
}

/** Field groups: saved and reset field by field. */
export const GROUPS = ["schedule", "ingestion", "auto_tailor", "alerts", "resume"] as const;
/** Documents: saved and reset whole. */
export const DOCUMENTS = ["search", "companies"] as const;
export type Group = (typeof GROUPS)[number] | (typeof DOCUMENTS)[number];

/**
 * The PATCH body: only what differs from the saved values. A value equal to its
 * fallback is sent as null, so it follows .env or the file again instead of being pinned.
 */
export function buildPatch(draft: SettingsValues, saved: SettingsRead): SettingsPatch {
  const patch: Record<string, unknown> = {};
  for (const g of GROUPS) {
    const fields: Record<string, unknown> = {};
    for (const [f, v] of Object.entries(draft[g])) {
      if (same(v, (saved.values[g] as Record<string, unknown>)[f])) continue;
      fields[f] = same(v, (saved.fallback[g] as Record<string, unknown>)[f]) ? null : v;
    }
    if (Object.keys(fields).length) patch[g] = fields;
  }
  for (const d of DOCUMENTS) {
    if (!same(draft[d], saved.values[d])) patch[d] = same(draft[d], saved.fallback[d]) ? null : draft[d];
  }
  return patch as SettingsPatch;
}

/** The key of `source` that covers a field path: search and companies are saved whole. */
export const sourceKey = (path: string) =>
  path.startsWith("search.") ? "search" : path.split(".").slice(0, 2).join(".");

// --- limits and client-side checks ---------------------------------------------------

type Limit = { min: number; max?: number; integer?: boolean; nullable?: boolean };

/** Mirrors the backend's bounds (app/schemas/settings.py), so most mistakes never reach it. */
export const LIMITS: Record<string, Limit> = {
  "schedule.first_hour": { min: 0, max: 23, integer: true },
  "schedule.every_hours": { min: 1, max: 24, integer: true },
  "schedule.utc_offset_hours": { min: -12, max: 14, integer: true },
  "ingestion.max_age_days": { min: 1, max: 365, integer: true },
  "ingestion.dedupe_days": { min: 0, max: 365, integer: true },
  "ingestion.jobindex_max_details": { min: 0, max: 200, integer: true },
  "search.threshold": { min: 0, max: 100, integer: true },
  "search.years_experience": { min: 0, nullable: true },
  "search.max_age_days": { min: 1, integer: true, nullable: true },
  "search.weights.skills": { min: 0 },
  "search.weights.title": { min: 0 },
  "search.weights.seniority": { min: 0 },
  "search.weights.freshness": { min: 0 },
  "search.weights.remote": { min: 0 },
  "auto_tailor.top_n": { min: 0, max: 50, integer: true },
  "auto_tailor.daily_token_limit": { min: 0, max: 100_000_000, integer: true },
  "alerts.lookback_days": { min: 1, max: 365, integer: true },
  "alerts.max_descriptions": { min: 0, max: 500, integer: true },
  "resume.max_pages": { min: 1, max: 10, integer: true },
};

const SLUG = /^[A-Za-z0-9._-]+$/;

/** Errors the form can see without asking the API, keyed by field path. */
export function validate(draft: SettingsValues): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const [path, lim] of Object.entries(LIMITS)) {
    const v = getPath(draft, path);
    if (v == null && lim.nullable) continue;
    if (typeof v !== "number" || !Number.isFinite(v)) errors[path] = "Enter a number.";
    else if (lim.integer && !Number.isInteger(v)) errors[path] = "Enter a whole number.";
    else if (v < lim.min || (lim.max != null && v > lim.max))
      errors[path] = lim.max != null ? `Between ${lim.min} and ${lim.max}.` : `At least ${lim.min}.`;
  }
  if (!draft.alerts.label.trim()) errors["alerts.label"] = "Required.";
  for (const [platform, boards] of Object.entries(draft.companies)) {
    const seen = new Set<string>();
    (boards ?? []).forEach((b, i) => {
      const path = `companies.${platform}.${i}.slug`;
      if (!b.slug) errors[path] = "Required.";
      else if (!SLUG.test(b.slug)) errors[path] = "Letters, digits, '.', '_' and '-' only.";
      else if (seen.has(b.slug.toLowerCase())) errors[path] = "Listed twice.";
      seen.add(b.slug.toLowerCase());
    });
  }
  return errors;
}

/** FastAPI 422 detail → errors keyed by field path ("schedule.first_hour"). */
export function serverErrors(detail: unknown): Record<string, string> {
  const out: Record<string, string> = {};
  if (!Array.isArray(detail)) return out;
  for (const d of detail as { loc?: (string | number)[]; msg?: string }[]) {
    const path = (d.loc ?? []).filter((p) => p !== "body").join(".");
    out[path || "_"] = (d.msg ?? "Invalid.").replace(/^Value error, /, "");
  }
  return out;
}

// --- context -------------------------------------------------------------------------

type Form = {
  draft: SettingsValues;
  saved: SettingsRead;
  errors: Record<string, string>;
  set: (path: string, value: unknown) => void;
};

const FormContext = createContext<Form | null>(null);
export const FormProvider = FormContext.Provider;

export function useForm(): Form {
  const f = useContext(FormContext);
  if (!f) throw new Error("useForm outside the Settings form");
  return f;
}

/** One field: its draft value, setter, reset, source and error. */
export function useField<T>(path: string) {
  const { draft, saved, errors, set } = useForm();
  const value = getPath(draft, path) as T;
  const fallback = getPath(saved.fallback, path) as T;
  return {
    value,
    set: (v: T) => set(path, v),
    fallback,
    reset: () => set(path, clone(fallback)),
    resettable: !same(value, fallback),
    changed: !same(value, getPath(saved.values, path)),
    source: saved.source[sourceKey(path)] as SettingSource | undefined,
    // An error on one item of a list ("search.blocked_keywords.0") shows on the list.
    error:
      errors[path] ??
      Object.entries(errors).find(([k]) => k.startsWith(path + ".") && /^\d+$/.test(k.slice(path.length + 1)))?.[1],
  };
}

// --- field chrome --------------------------------------------------------------------

const SOURCE_LABEL: Record<SettingSource, string> = { saved: "saved", env: ".env", file: "file", default: "default" };
const SOURCE_TITLE: Record<SettingSource, string> = {
  saved: "Saved on this page",
  env: "From .env",
  file: "From the JSON file in backend/data",
  default: "Apta's default",
};

export function display(v: unknown): string {
  if (v == null || v === "") return "empty";
  if (Array.isArray(v)) return v.length ? v.join(", ") : "none";
  if (typeof v === "boolean") return v ? "on" : "off";
  if (typeof v === "object") return "the file's values";
  return String(v);
}

/**
 * Label, hint, where the value comes from, Reset, and the error. `children` gets the
 * input id so the label points at it.
 */
export function Field({
  path,
  label,
  hint,
  children,
  className,
  showSource = true,
}: {
  path: string;
  label: string;
  hint?: ReactNode;
  children: (id: string) => ReactNode;
  className?: string;
  showSource?: boolean;
}) {
  const id = useId();
  const f = useField<unknown>(path);
  return (
    <div className={cn("grid gap-1 py-2", className)} data-field={path}>
      <div className="flex flex-wrap items-center gap-x-2">
        <label htmlFor={id} className="font-medium">
          {label}
        </label>
        {f.changed && (
          <span className="h-1.5 w-1.5 rounded-full bg-accent" title="Changed, not saved" aria-label="changed" />
        )}
        {showSource && f.source && (
          <span className="text-xs text-fg-muted" title={SOURCE_TITLE[f.source]} data-testid="source">
            {SOURCE_LABEL[f.source]}
          </span>
        )}
        {f.resettable && (
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto text-fg-muted"
            onClick={f.reset}
            aria-label={`Reset ${label}`}
            title={`Back to ${display(f.fallback)}`}
          >
            Reset
          </Button>
        )}
      </div>
      {children(id)}
      {f.error ? (
        <p role="alert" className="text-xs text-danger">
          {f.error}
        </p>
      ) : (
        hint && <p className="text-xs text-fg-muted">{hint}</p>
      )}
    </div>
  );
}

const inputCls =
  "h-7 rounded border border-border bg-bg px-2 font-mono text-xs tabular-nums outline-none focus:border-accent aria-invalid:border-danger";

/** Keeps the text being typed ("1." or "") while the draft holds a number, NaN or null. */
export function NumberInput({
  path,
  id,
  className,
  placeholder,
}: {
  path: string;
  id?: string;
  className?: string;
  placeholder?: string;
}) {
  const f = useField<number | null>(path);
  const lim = LIMITS[path];
  const fmt = (v: number | null) => (v == null || Number.isNaN(v) ? "" : String(v));
  const parse = (t: string) => (t.trim() === "" ? (lim?.nullable ? null : NaN) : Number(t));
  const [text, setText] = useState(fmt(f.value));
  const [seen, setSeen] = useState(f.value);
  if (!same(seen, f.value)) {
    // Changed from outside (reset, discard, save): show it.
    setSeen(f.value);
    if (!same(parse(text), f.value)) setText(fmt(f.value));
  }
  return (
    <input
      id={id}
      inputMode={lim?.integer ? "numeric" : "decimal"}
      className={cn(inputCls, "w-24", className)}
      value={text}
      placeholder={placeholder}
      aria-invalid={!!f.error || undefined}
      onChange={(e) => {
        setText(e.target.value);
        const v = parse(e.target.value);
        setSeen(v);
        f.set(v);
      }}
    />
  );
}

export function TextInput({ path, id, className }: { path: string; id?: string; className?: string }) {
  const f = useField<string>(path);
  return (
    <input
      id={id}
      className={cn(inputCls, "w-64", className)}
      value={f.value ?? ""}
      aria-invalid={!!f.error || undefined}
      onChange={(e) => f.set(e.target.value)}
    />
  );
}

/** A list of strings, one per line. Blank lines are dropped. */
export function ListInput({ path, id, rows = 3 }: { path: string; id?: string; rows?: number }) {
  const f = useField<string[]>(path);
  const parse = (t: string) =>
    t
      .split("\n")
      .map((s) => s.trim())
      .filter(Boolean);
  const [text, setText] = useState((f.value ?? []).join("\n"));
  const [seen, setSeen] = useState(f.value);
  if (!same(seen, f.value)) {
    setSeen(f.value);
    if (!same(parse(text), f.value)) setText((f.value ?? []).join("\n"));
  }
  return (
    <textarea
      id={id}
      rows={rows}
      className={cn(inputCls, "h-auto w-full max-w-md py-1 leading-5")}
      value={text}
      placeholder="One per line"
      aria-invalid={!!f.error || undefined}
      onChange={(e) => {
        setText(e.target.value);
        const v = parse(e.target.value);
        setSeen(v);
        f.set(v);
      }}
    />
  );
}

export function Checkbox({
  checked,
  onChange,
  label,
  id,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: ReactNode;
  id?: string;
}) {
  return (
    <label className="inline-flex items-center gap-1.5">
      <input id={id} type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}

export function Section({ title, intro, children }: { title: string; intro?: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={title} className="max-w-3xl px-6 py-4">
      <h2 className="text-sm font-semibold">{title}</h2>
      {intro && <p className="mt-1 mb-2 text-xs text-fg-muted">{intro}</p>}
      <div className="divide-y divide-border">{children}</div>
    </section>
  );
}

export { inputCls };
