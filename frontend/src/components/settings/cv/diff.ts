// Field-by-field diff of two master-CV versions.
//
// List items are matched by a stable key (id, then category/label/name/institution)
// rather than by position, so moving a role or adding one at the top shows as one
// change, not as every later item changing. Lists of plain strings (tech, keywords,
// details) compare as a whole and show what was added and removed.

export type Change = {
  /** Readable location, e.g. "Experience › Example Ltd › Highlight exp-1-h1 › text". */
  where: string;
  kind: "added" | "removed" | "changed";
  before?: string;
  after?: string;
};

type Json = null | boolean | number | string | Json[] | { [k: string]: Json };
type Obj = { [k: string]: Json };

const isObj = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);

const SECTION_LABEL: Record<string, string> = {
  basics: "Contact",
  skills: "Skills",
  experience: "Experience",
  projects: "Projects",
  education: "Education",
  certifications: "Certifications",
  languages: "Languages",
  highlights: "Highlight",
  links: "Link",
  metrics: "Metric",
};

/** A list item's identity, and how it is shown in a path. */
function itemKey(item: Json, index: number): { key: string; label: string } {
  if (isObj(item)) {
    if (typeof item.id === "string") {
      // Roles and projects read better by name; highlights keep their id.
      const name = item.company ?? item.name;
      return { key: `id:${item.id}`, label: typeof name === "string" ? name : item.id };
    }
    for (const k of ["category", "label", "name", "institution", "language"]) {
      if (typeof item[k] === "string") return { key: `${k}:${item[k]}`, label: item[k] as string };
    }
  }
  return { key: `#${index}`, label: `#${index + 1}` };
}

export function show(v: Json | undefined): string {
  if (v === undefined || v === null || v === "") return "";
  if (Array.isArray(v) && v.every((x) => !isObj(x) && !Array.isArray(x))) return v.join(", ");
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

const isScalarList = (v: Json | undefined): v is Json[] =>
  Array.isArray(v) && v.every((x) => !isObj(x) && !Array.isArray(x));

function walk(a: Json | undefined, b: Json | undefined, where: string[], out: Change[]): void {
  const here = where.join(" › ");
  const empty = (v: Json | undefined) =>
    v === undefined || v === null || v === "" || (Array.isArray(v) && v.length === 0);

  if (empty(a) && empty(b)) return;
  if (empty(a) || empty(b)) {
    // A whole item or field came or went: one line, not one per sub-field.
    out.push(
      empty(a) ? { where: here, kind: "added", after: show(b) } : { where: here, kind: "removed", before: show(a) },
    );
    return;
  }

  if (isScalarList(a) && isScalarList(b)) {
    const as = a.map(String);
    const bs = b.map(String);
    if (as.join("\u0000") === bs.join("\u0000")) return;
    const added = bs.filter((x) => !as.includes(x));
    const removed = as.filter((x) => !bs.includes(x));
    out.push({
      where: here,
      kind: "changed",
      before: removed.length || added.length ? removed.join(", ") : as.join(", "),
      after: removed.length || added.length ? added.join(", ") : `${bs.join(", ")} (reordered)`,
    });
    return;
  }

  if (Array.isArray(a) && Array.isArray(b)) {
    const label = SECTION_LABEL[where[where.length - 1]?.toLowerCase() ?? ""];
    const parent = label && where.length > 1 ? [...where.slice(0, -1), label] : where;
    const ka = new Map(a.map((x, i) => [itemKey(x, i).key, { x, ...itemKey(x, i) }]));
    const kb = new Map(b.map((x, i) => [itemKey(x, i).key, { x, ...itemKey(x, i) }]));
    for (const [k, { x, label: l }] of ka) walk(x, kb.get(k)?.x, [...parent, l], out);
    for (const [k, { x, label: l }] of kb) if (!ka.has(k)) walk(undefined, x, [...parent, l], out);
    const orderA = [...ka.keys()].filter((k) => kb.has(k));
    const orderB = [...kb.keys()].filter((k) => ka.has(k));
    if (orderA.join() !== orderB.join()) {
      out.push({
        where: here,
        kind: "changed",
        before: orderA.map((k) => ka.get(k)!.label).join(", "),
        after: `${orderB.map((k) => kb.get(k)!.label).join(", ")} (reordered)`,
      });
    }
    return;
  }

  if (isObj(a) && isObj(b)) {
    for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) walk(a[k], b[k], [...where, k], out);
    return;
  }

  if (show(a) !== show(b)) out.push({ where: here, kind: "changed", before: show(a), after: show(b) });
}

/** Changes from `before` to `after` (two MasterCVData bodies), in CV order. */
export function diffCv(before: unknown, after: unknown): Change[] {
  const out: Change[] = [];
  const a = (before ?? {}) as Obj;
  const b = (after ?? {}) as Obj;
  for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) {
    walk(a[k], b[k], [SECTION_LABEL[k] ?? k], out);
  }
  return out;
}
