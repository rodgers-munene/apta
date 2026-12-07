"use client";

// The structured master-CV form. It edits a copy; saving posts it as a new version,
// so the version it started from (and every draft made from that) stays as it was.
import { createContext, useContext, useId, useState, type ReactNode } from "react";

import { Button, cn } from "@/components/ui";
import type { MasterCVData } from "@/lib/types";

import { getPath, same, setPath } from "../form";

// --- values --------------------------------------------------------------------------

const SLUG = /^[a-z0-9][a-z0-9-]*$/;
const YEAR_MONTH = /^\d{4}-(0[1-9]|1[0-2])$/;
const URL_RE = /^https?:\/\/\S+$/i;

/** Fill the lists an imported or older file may leave out, so the form can index them. */
export function normalizeCv(data: Partial<MasterCVData> & { basics: MasterCVData["basics"] }): MasterCVData {
  const hl = (h: MasterCVData["experience"][number]["highlights"][number]) => ({
    ...h,
    metrics: h.metrics ?? [],
    keywords: h.keywords ?? [],
  });
  return {
    basics: { ...data.basics, links: data.basics.links ?? [] },
    skills: (data.skills ?? []).map((g) => ({ ...g, keywords: g.keywords ?? [] })),
    experience: (data.experience ?? []).map((e) => ({
      ...e,
      tech: e.tech ?? [],
      highlights: (e.highlights ?? []).map(hl),
    })),
    projects: (data.projects ?? []).map((p) => ({
      ...p,
      tech: p.tech ?? [],
      highlights: (p.highlights ?? []).map(hl),
    })),
    education: (data.education ?? []).map((e) => ({ ...e, details: e.details ?? [] })),
    certifications: data.certifications ?? [],
    languages: data.languages ?? [],
  };
}

/** Trim strings and turn empty optional fields into null, as the API expects. */
export function cleanCv(data: MasterCVData): MasterCVData {
  const walk = (v: unknown): unknown => {
    if (typeof v === "string") return v.trim() === "" ? null : v.trim();
    if (Array.isArray(v)) return v.map(walk).filter((x) => x !== null);
    if (v && typeof v === "object") return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, walk(x)]));
    return v;
  };
  return walk(data) as MasterCVData;
}

/** Client-side checks that mirror the API's, keyed by path ("experience.0.start"). */
export function validateCv(d: MasterCVData): Record<string, string> {
  const e: Record<string, string> = {};
  const req = (path: string, what = "Required.") => {
    const v = getPath(d, path);
    if (typeof v !== "string" || !v.trim()) e[path] = what;
  };
  const month = (path: string, required: boolean) => {
    const v = (getPath(d, path) as string | null | undefined)?.trim();
    if (!v) {
      if (required) e[path] = "Required (YYYY-MM).";
    } else if (!YEAR_MONTH.test(v)) e[path] = "Use YYYY-MM, e.g. 2024-03.";
  };
  const ids = new Map<string, string>();
  const id = (path: string) => {
    const v = ((getPath(d, path) as string | undefined) ?? "").trim();
    if (!v) e[path] = "Required.";
    else if (!SLUG.test(v)) e[path] = "Lowercase letters, digits and dashes, e.g. exp-acme.";
    else if (ids.has(v)) e[path] = `Already used by ${ids.get(v)}.`;
    else ids.set(v, path);
  };
  const url = (path: string, required: boolean) => {
    const v = ((getPath(d, path) as string | null | undefined) ?? "").trim();
    if (!v) {
      if (required) e[path] = "Required.";
    } else if (!URL_RE.test(v)) e[path] = "Start with http:// or https://.";
  };

  req("basics.name");
  req("basics.email");
  d.basics.links.forEach((_, i) => {
    req(`basics.links.${i}.label`);
    url(`basics.links.${i}.url`, true);
  });
  d.skills.forEach((g, i) => {
    req(`skills.${i}.category`);
    if (!g.keywords.length) e[`skills.${i}.keywords`] = "Add at least one skill.";
  });
  for (const kind of ["experience", "projects"] as const) {
    d[kind].forEach((item, i) => {
      const p = `${kind}.${i}`;
      id(`${p}.id`);
      if (kind === "experience") {
        req(`${p}.company`);
        req(`${p}.title`);
      } else {
        req(`${p}.name`);
        url(`${p}.url`, false);
      }
      month(`${p}.start`, kind === "experience");
      month(`${p}.end`, false);
      item.highlights.forEach((_, j) => {
        id(`${p}.highlights.${j}.id`);
        req(`${p}.highlights.${j}.text`);
      });
    });
  }
  d.education.forEach((_, i) => {
    req(`education.${i}.institution`);
    req(`education.${i}.degree`);
  });
  (d.languages ?? []).forEach((_, i) => req(`languages.${i}.language`));
  return e;
}

/** A highlight id not used anywhere in the CV: "<parent>-h<n>". */
function freshId(d: MasterCVData, prefix: string): string {
  const used = new Set<string>();
  for (const x of [...d.experience, ...d.projects]) {
    used.add(x.id);
    x.highlights.forEach((h) => used.add(h.id));
  }
  for (let n = 1; ; n++) if (!used.has(`${prefix}${n}`)) return `${prefix}${n}`;
}

// --- context -------------------------------------------------------------------------

type Ctx = {
  draft: MasterCVData;
  base: MasterCVData;
  errors: Record<string, string>;
  set: (path: string, value: unknown) => void;
};
const CvContext = createContext<Ctx | null>(null);

function useCvField<T>(path: string) {
  const c = useContext(CvContext);
  if (!c) throw new Error("useCvField outside the CV editor");
  return {
    value: getPath(c.draft, path) as T,
    set: (v: unknown) => c.set(path, v),
    error: c.errors[path],
    changed: !same(getPath(c.draft, path) ?? "", getPath(c.base, path) ?? ""),
  };
}

const input =
  "h-7 w-full rounded border border-border bg-bg px-2 text-xs outline-none focus:border-accent aria-invalid:border-danger";

function F({
  path,
  label,
  kind = "text",
  placeholder,
  className,
}: {
  path: string;
  label: string;
  kind?: "text" | "area" | "list" | "lines";
  placeholder?: string;
  className?: string;
}) {
  const id = useId();
  const f = useCvField<string | string[] | null | undefined>(path);
  const isList = kind === "list" || kind === "lines";
  const sep = kind === "list" ? ", " : "\n";
  const parse = (t: string) =>
    t
      .split(kind === "list" ? /[,\n]/ : "\n")
      .map((s) => s.trim())
      .filter(Boolean);
  const fmt = (v: typeof f.value) => (isList ? ((v as string[] | undefined) ?? []).join(sep) : ((v as string) ?? ""));
  // Lists keep what is being typed ("Go, ") while the draft holds the parsed items.
  const [text, setText] = useState(fmt(f.value));
  const [seen, setSeen] = useState(f.value);
  if (isList && !same(seen, f.value)) {
    setSeen(f.value);
    if (!same(parse(text), f.value)) setText(fmt(f.value));
  }
  const value = isList ? text : fmt(f.value);
  const onChange = (t: string) => {
    if (!isList) return f.set(t);
    setText(t);
    const v = parse(t);
    setSeen(v);
    f.set(v);
  };
  const multiline = kind === "area" || kind === "lines";
  return (
    <div className={cn("grid content-start gap-0.5", className)} data-field={path}>
      <label htmlFor={id} className="flex items-center gap-1.5 text-xs text-fg-muted">
        {label}
        {f.changed && (
          <span className="h-1.5 w-1.5 rounded-full bg-accent" title="Changed, not saved" aria-hidden="true" />
        )}
      </label>
      {multiline ? (
        <textarea
          id={id}
          rows={kind === "area" ? 3 : 2}
          className={cn(input, "h-auto py-1 leading-5")}
          value={value}
          placeholder={placeholder ?? (kind === "lines" ? "One per line" : undefined)}
          aria-invalid={!!f.error || undefined}
          onChange={(e) => onChange(e.target.value)}
        />
      ) : (
        <input
          id={id}
          className={input}
          value={value}
          placeholder={placeholder ?? (kind === "list" ? "Comma-separated" : undefined)}
          aria-invalid={!!f.error || undefined}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
      {f.error && (
        <p role="alert" className="text-xs text-danger">
          {f.error}
        </p>
      )}
    </div>
  );
}

/** A list of items with add, remove and move. `name` labels each item's group. */
function Items<T>({
  path,
  noun,
  name,
  make,
  children,
}: {
  path: string;
  noun: string;
  name: (item: T, i: number) => string;
  make: () => T;
  children: (p: string, item: T, i: number) => ReactNode;
}) {
  const f = useCvField<T[]>(path);
  const items = f.value ?? [];
  const move = (i: number, by: number) => {
    const next = [...items];
    [next[i], next[i + by]] = [next[i + by], next[i]];
    f.set(next);
  };
  return (
    <div className="grid gap-2">
      {items.map((item, i) => {
        const label = name(item, i);
        return (
          <fieldset key={i} aria-label={label} className="grid gap-2 rounded border border-border p-2">
            <legend className="flex items-center gap-1 px-1 text-xs font-medium">
              {label}
              <Button
                size="sm"
                variant="ghost"
                disabled={i === 0}
                onClick={() => move(i, -1)}
                aria-label={`Move ${label} up`}
              >
                ↑
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={i === items.length - 1}
                onClick={() => move(i, 1)}
                aria-label={`Move ${label} down`}
              >
                ↓
              </Button>
              <Button
                size="sm"
                variant="ghost"
                className="text-danger"
                onClick={() => f.set(items.filter((_, j) => j !== i))}
                aria-label={`Remove ${label}`}
              >
                Remove
              </Button>
            </legend>
            {children(`${path}.${i}`, item, i)}
          </fieldset>
        );
      })}
      <div>
        <Button size="sm" onClick={() => f.set([...items, make()])}>
          Add {noun}
        </Button>
      </div>
    </div>
  );
}

type Hl = MasterCVData["experience"][number]["highlights"][number];

function Highlights({ path, owner }: { path: string; owner: string }) {
  const c = useContext(CvContext)!;
  const ownerId = (getPath(c.draft, `${path.replace(/\.highlights$/, "")}.id`) as string) || "item";
  return (
    <Items<Hl>
      path={path}
      noun="highlight"
      name={(h, i) => `${owner} highlight ${i + 1}`}
      make={() => ({ id: freshId(c.draft, `${ownerId}-h`), text: "", metrics: [], keywords: [] })}
    >
      {(p, h) => (
        <div className="grid grid-cols-[10rem_1fr] gap-2">
          <F path={`${p}.id`} label="Id" />
          <F path={`${p}.keywords`} label="Keywords" kind="list" />
          <F path={`${p}.text`} label="Text" kind="area" className="col-span-2" />
          {h.metrics.length > 0 && (
            <p className="col-span-2 text-xs text-fg-muted">
              {h.metrics.length} metric{h.metrics.length > 1 ? "s" : ""} kept as they are (edit them in the JSON).
            </p>
          )}
        </div>
      )}
    </Items>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="grid gap-2 py-3">
      <h3 className="text-xs font-semibold tracking-wide text-fg-muted uppercase">{title}</h3>
      {children}
    </section>
  );
}

// --- form ----------------------------------------------------------------------------

export function CvForm({
  draft,
  base,
  errors,
  onChange,
}: {
  draft: MasterCVData;
  base: MasterCVData;
  errors: Record<string, string>;
  onChange: (next: MasterCVData, path: string) => void;
}) {
  const set = (path: string, value: unknown) => onChange(setPath(draft, path, value), path);
  return (
    <CvContext.Provider value={{ draft, base, errors, set }}>
      <div className="divide-y divide-border">
        <Group title="Contact">
          <div className="grid grid-cols-2 gap-2">
            <F path="basics.name" label="Name" />
            <F path="basics.headline" label="Headline" />
            <F path="basics.email" label="Email" />
            <F path="basics.phone" label="Phone" />
            <F path="basics.location" label="Location" />
            <F path="basics.pronouns" label="Pronouns" />
          </div>
          <Items<MasterCVData["basics"]["links"][number]>
            path="basics.links"
            noun="link"
            name={(l, i) => `Link ${i + 1}${l.label ? `: ${l.label}` : ""}`}
            make={() => ({ label: "", url: "" })}
          >
            {(p) => (
              <div className="grid grid-cols-[10rem_1fr] gap-2">
                <F path={`${p}.label`} label="Label" />
                <F path={`${p}.url`} label="URL" />
              </div>
            )}
          </Items>
        </Group>

        <Group title="Summary">
          <F path="basics.summary" label="Summary" kind="area" />
        </Group>

        <Group title="Experience">
          <Items<MasterCVData["experience"][number]>
            path="experience"
            noun="role"
            name={(e, i) => `Role ${i + 1}${e.company ? `: ${e.company}` : ""}`}
            make={() => ({
              id: freshId(draft, "exp-"),
              company: "",
              title: "",
              start: "",
              tech: [],
              highlights: [],
            })}
          >
            {(p, e, i) => (
              <>
                <div className="grid grid-cols-3 gap-2">
                  <F path={`${p}.company`} label="Company" />
                  <F path={`${p}.title`} label="Title" />
                  <F path={`${p}.id`} label="Id" />
                  <F path={`${p}.start`} label="Start" placeholder="YYYY-MM" />
                  <F path={`${p}.end`} label="End" placeholder="Blank = current" />
                  <F path={`${p}.employment_type`} label="Type" placeholder="Full-time" />
                  <F path={`${p}.location`} label="Location" />
                  <F path={`${p}.tech`} label="Tech" kind="list" className="col-span-2" />
                  <F path={`${p}.summary`} label="Role summary" kind="area" className="col-span-3" />
                </div>
                <Highlights path={`${p}.highlights`} owner={`Role ${i + 1}`} />
              </>
            )}
          </Items>
        </Group>

        <Group title="Projects">
          <Items<MasterCVData["projects"][number]>
            path="projects"
            noun="project"
            name={(x, i) => `Project ${i + 1}${x.name ? `: ${x.name}` : ""}`}
            make={() => ({ id: freshId(draft, "proj-"), name: "", tech: [], highlights: [] })}
          >
            {(p, _x, i) => (
              <>
                <div className="grid grid-cols-3 gap-2">
                  <F path={`${p}.name`} label="Name" />
                  <F path={`${p}.role`} label="Role" />
                  <F path={`${p}.id`} label="Id" />
                  <F path={`${p}.start`} label="Start" placeholder="YYYY-MM" />
                  <F path={`${p}.end`} label="End" placeholder="YYYY-MM" />
                  <F path={`${p}.url`} label="URL" />
                  <F path={`${p}.tech`} label="Tech" kind="list" className="col-span-3" />
                  <F path={`${p}.description`} label="Description" kind="area" className="col-span-3" />
                </div>
                <Highlights path={`${p}.highlights`} owner={`Project ${i + 1}`} />
              </>
            )}
          </Items>
        </Group>

        <Group title="Skills">
          <Items<MasterCVData["skills"][number]>
            path="skills"
            noun="skill group"
            name={(g, i) => `Skill group ${i + 1}${g.category ? `: ${g.category}` : ""}`}
            make={() => ({ category: "", keywords: [] })}
          >
            {(p) => (
              <div className="grid grid-cols-[10rem_1fr] gap-2">
                <F path={`${p}.category`} label="Category" />
                <F path={`${p}.keywords`} label="Skills" kind="list" />
              </div>
            )}
          </Items>
        </Group>

        <Group title="Education">
          <Items<MasterCVData["education"][number]>
            path="education"
            noun="education"
            name={(x, i) => `Education ${i + 1}${x.institution ? `: ${x.institution}` : ""}`}
            make={() => ({ institution: "", degree: "", details: [] })}
          >
            {(p) => (
              <div className="grid grid-cols-3 gap-2">
                <F path={`${p}.institution`} label="Institution" />
                <F path={`${p}.degree`} label="Degree" />
                <F path={`${p}.field`} label="Field" />
                <F path={`${p}.location`} label="Location" />
                <F path={`${p}.start`} label="Start" />
                <F path={`${p}.end`} label="End" />
                <F path={`${p}.details`} label="Details" kind="lines" className="col-span-3" />
              </div>
            )}
          </Items>
        </Group>

        <Group title="Languages">
          <Items<NonNullable<MasterCVData["languages"]>[number]>
            path="languages"
            noun="language"
            name={(x, i) => `Language ${i + 1}${x.language ? `: ${x.language}` : ""}`}
            make={() => ({ language: "", fluency: "" })}
          >
            {(p) => (
              <div className="grid grid-cols-2 gap-2">
                <F path={`${p}.language`} label="Language" placeholder="French" />
                <F path={`${p}.fluency`} label="Level" placeholder="Fluent, Native, B2…" />
              </div>
            )}
          </Items>
        </Group>
      </div>
    </CvContext.Provider>
  );
}
