"use client";

import { useEffect, useState } from "react";

import { Button, cn, Spinner, Table, TBody, Td, Th, THead, Tr } from "@/components/ui";
import { sourceLabel } from "@/lib/jobLabels";
import {
  useCheckCompany,
  useIngestRuns,
  useIngestSources,
  useSearchPreview,
  useSaveSecret,
  useSecrets,
  useTestConnection,
} from "@/lib/queries";
import type { CompanyBoard, CompanyCheck, components, ConnectionTest, SearchPrefs, SecretsRead } from "@/lib/types";

import { Checkbox, Field, inputCls, ListInput, NumberInput, Section, TextInput, useField, useForm } from "./form";

type Run = components["schemas"]["IngestRunRead"];

// --- schedule ------------------------------------------------------------------------

/** Local hours of the day the worker runs at (backend: schedule.run_hours). */
export function runHours(first: number, every: number): number[] {
  if (!Number.isFinite(first) || !Number.isFinite(every)) return [];
  const e = Math.max(1, Math.min(Math.trunc(every), 24));
  const n = Math.ceil(24 / e);
  return [...new Set(Array.from({ length: n }, (_, i) => (((first + i * e) % 24) + 24) % 24))].sort((a, b) => a - b);
}

/** The next `n` run times after `now`, as UTC instants. */
export function nextRuns(now: Date, n: number, first: number, every: number, offset: number): Date[] {
  const hours = runHours(first, every);
  if (!hours.length || !Number.isFinite(offset)) return [];
  const shift = offset * 3_600_000;
  const local = new Date(now.getTime() + shift);
  const out: Date[] = [];
  for (let day = 0; day < 3 && out.length < n; day++) {
    for (const h of hours) {
      const t = Date.UTC(local.getUTCFullYear(), local.getUTCMonth(), local.getUTCDate() + day, h) - shift;
      if (t > now.getTime() && out.length < n) out.push(new Date(t));
    }
  }
  return out;
}

const tzLabel = (offset: number) => `UTC${offset >= 0 ? "+" : "−"}${Math.abs(offset)}`;

/** A run time shown in the schedule's own time zone, not the browser's. */
function localTime(at: Date, offset: number) {
  return new Date(at.getTime() + offset * 3_600_000).toLocaleString(undefined, {
    timeZone: "UTC",
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

const runTime = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

export function ScheduleSection() {
  const { draft, errors } = useForm();
  const { first_hour, every_hours, utc_offset_hours, sources } = draft.schedule;
  const [now, setNow] = useState<Date | null>(null);
  useEffect(() => {
    setNow(new Date());
    const t = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(t);
  }, []);
  const invalid = ["first_hour", "every_hours", "utc_offset_hours"].some((f) => errors[`schedule.${f}`]);
  const hours = invalid ? [] : runHours(first_hour, every_hours);
  const upcoming = now && sources.length && !invalid ? nextRuns(now, 4, first_hour, every_hours, utc_offset_hours) : [];

  return (
    <Section
      title="Schedule"
      intro="When the worker fetches, and from which sources. The worker picks changes up within a minute of saving."
    >
      <div className="py-2">
        <div className="mb-1 flex items-baseline justify-between text-xs text-fg-muted">
          <span>Runs at (local time, {Number.isFinite(utc_offset_hours) ? tzLabel(utc_offset_hours) : "?"})</span>
          <span>{hours.length} a day</span>
        </div>
        <ol className="grid grid-cols-24 overflow-hidden rounded border border-border" data-testid="clock-strip">
          {Array.from({ length: 24 }, (_, h) => (
            <li
              key={h}
              data-on={hours.includes(h) || undefined}
              title={`${String(h).padStart(2, "0")}:00${hours.includes(h) ? " · run" : ""}`}
              className={cn(
                "border-r border-border py-1 text-center font-mono text-[10px] tabular-nums last:border-r-0",
                hours.includes(h) ? (sources.length ? "bg-accent text-white" : "bg-border/60") : "text-fg-muted",
              )}
            >
              {String(h).padStart(2, "0")}
            </li>
          ))}
        </ol>
        <p className="mt-1.5 text-xs text-fg-muted" data-testid="next-runs">
          {!sources.length
            ? "No source is on, so the worker doesn't run."
            : !upcoming.length
              ? "Next runs: fix the fields below."
              : `Next runs: ${upcoming.map((d) => localTime(d, utc_offset_hours)).join(" · ")}`}
        </p>
      </div>

      <div className="flex flex-wrap gap-x-8">
        <Field path="schedule.first_hour" label="First run" hint="Local hour, 0–23.">
          {(id) => <NumberInput path="schedule.first_hour" id={id} />}
        </Field>
        <Field path="schedule.every_hours" label="Every" hint="Hours between runs, 1–24.">
          {(id) => <NumberInput path="schedule.every_hours" id={id} />}
        </Field>
        <Field path="schedule.utc_offset_hours" label="UTC offset" hint="Kenya is +3.">
          {(id) => <NumberInput path="schedule.utc_offset_hours" id={id} />}
        </Field>
      </div>

      <SourceToggles />

      <RecordToggle />
    </Section>
  );
}

function RecordToggle() {
  const f = useField<boolean>("schedule.record_postings");
  return (
    <div className="py-2" data-field="schedule.record_postings">
      <Checkbox
        id="record-postings"
        checked={!!f.value}
        onChange={f.set}
        label={
          <span className="flex items-center gap-2">
            <span className="font-medium">Record postings</span>
            {f.changed && <span className="h-1.5 w-1.5 rounded-full bg-accent" aria-hidden />}
          </span>
        }
      />
      <p className="mt-0.5 text-xs text-fg-muted">
        Each scheduled run also appends what it fetched to data/eval/postings/&lt;date&gt;.jsonl, for tuning the score.
      </p>
    </div>
  );
}

function SourceToggles() {
  const f = useField<string[]>("schedule.sources");
  const sources = useIngestSources();
  const runs = useIngestRuns();
  const latest = new Map<string, Run>();
  for (const r of runs.data ?? []) if (!latest.has(r.source)) latest.set(r.source, r);
  const on = new Set(f.value);
  const toggle = (name: string, v: boolean) =>
    f.set((sources.data ?? []).map((s) => s.name).filter((n) => (n === name ? v : on.has(n))));

  return (
    <Field path="schedule.sources" label="Sources" hint="Only the ones turned on run on the schedule.">
      {() =>
        sources.isPending ? (
          <p className="text-xs text-fg-muted">
            <Spinner className="mr-1.5" />
            Loading sources…
          </p>
        ) : sources.isError ? (
          <p className="text-xs text-danger">Couldn&apos;t load sources: {sources.error.message}</p>
        ) : (
          <Table>
            <THead>
              <tr>
                <Th>On</Th>
                <Th className="w-full">Source</Th>
                <Th>Last run</Th>
                <Th className="text-right" title="Stored as queued">
                  New
                </Th>
                <Th className="text-right" title="Stored as rejected by the pre-filter">
                  Rej.
                </Th>
                <Th className="text-right">Err.</Th>
              </tr>
            </THead>
            <TBody>
              {(sources.data ?? []).map((s) => {
                const r = latest.get(s.name);
                return (
                  <Tr key={s.name} data-source={s.name}>
                    <Td>
                      <label className="flex justify-center">
                        <input
                          type="checkbox"
                          checked={on.has(s.name)}
                          onChange={(e) => toggle(s.name, e.target.checked)}
                          aria-label={`Run ${sourceLabel(s.name)} on the schedule`}
                        />
                      </label>
                    </Td>
                    <Td className="max-w-0">
                      <div className="truncate">{sourceLabel(s.name)}</div>
                      <div className="truncate text-xs text-fg-muted" title={s.description}>
                        {s.description}
                      </div>
                    </Td>
                    <Td className="font-mono text-xs whitespace-nowrap text-fg-muted">
                      {!r ? "never" : !r.finished_at ? "running…" : runTime(r.started_at)}
                    </Td>
                    <Td className="text-right font-mono text-xs text-fg-muted tabular-nums">{r?.new ?? "–"}</Td>
                    <Td className="text-right font-mono text-xs text-fg-muted tabular-nums">{r?.rejected ?? "–"}</Td>
                    <Td
                      className={cn(
                        "text-right font-mono text-xs tabular-nums",
                        r && (!r.ok || r.errors > 0) ? "text-danger" : "text-fg-muted",
                      )}
                    >
                      {r?.errors ?? "–"}
                    </Td>
                  </Tr>
                );
              })}
            </TBody>
          </Table>
        )
      }
    </Field>
  );
}

// --- sources -------------------------------------------------------------------------

export function SourcesSection() {
  return (
    <Section title="Sources" intro="What every source keeps before scoring. Applies to the next run.">
      <div className="flex flex-wrap gap-x-8">
        <Field path="ingestion.max_age_days" label="Oldest posting" hint="Days. Older postings are dropped.">
          {(id) => <NumberInput path="ingestion.max_age_days" id={id} />}
        </Field>
        <Field path="ingestion.dedupe_days" label="Duplicate window" hint="Days. Same company and title = duplicate.">
          {(id) => <NumberInput path="ingestion.dedupe_days" id={id} />}
        </Field>
        <Field path="ingestion.jobindex_max_details" label="JobIndex descriptions" hint="Fetched per run, 0–200.">
          {(id) => <NumberInput path="ingestion.jobindex_max_details" id={id} />}
        </Field>
      </div>
      <Field
        path="ingestion.title_keywords"
        label="Title keywords"
        hint="Keep a posting only if its title has one of these. Empty keeps all."
      >
        {(id) => <ListInput path="ingestion.title_keywords" id={id} />}
      </Field>
      <Field path="ingestion.search_terms" label="Search terms" hint="Run by sources that take a query.">
        {(id) => <ListInput path="ingestion.search_terms" id={id} />}
      </Field>
    </Section>
  );
}

// --- search preferences --------------------------------------------------------------

const WEIGHTS = ["skills", "title", "seniority", "freshness", "remote"] as const;
const LEVELS = ["intern", "junior", "mid", "senior", "lead"] as const;
const EMPLOYMENT = [
  ["full_time", "Full-time"],
  ["part_time", "Part-time"],
  ["contract", "Contract"],
  ["internship", "Internship"],
] as const;

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function SearchSection() {
  const { draft, saved, errors } = useForm();
  const search = draft.search;
  const weights: Partial<Record<(typeof WEIGHTS)[number], number>> = search.weights ?? {};
  const totalW = WEIGHTS.reduce((s, k) => s + (Number(weights[k]) || 0), 0);

  // The threshold doesn't change scores, so moving it doesn't refetch. Nothing is sent
  // while a field is invalid.
  const valid = !Object.keys(errors).some((k) => k.startsWith("search."));
  const prefs: SearchPrefs | undefined = valid ? { ...search, threshold: 0 } : undefined;
  const preview = useSearchPreview(useDebounced(prefs, 400));

  return (
    <Section
      title="Search preferences"
      intro="How the pre-filter scores postings (0–100). Below the threshold, a posting is stored as rejected."
    >
      <Field path="search.threshold" label="Threshold" hint={null}>
        {(id) => (
          <div className="flex flex-wrap items-center gap-3">
            <NumberInput path="search.threshold" id={id} />
            <ThresholdSlider />
          </div>
        )}
      </Field>
      <PreviewLine
        preview={preview.data}
        loading={preview.isFetching}
        error={preview.error?.message}
        threshold={search.threshold ?? 0}
        savedThreshold={saved.values.search.threshold ?? 0}
      />

      <div className="py-2">
        <p className="font-medium">Weights</p>
        <div className="mt-1 flex flex-wrap gap-x-6">
          {WEIGHTS.map((k) => (
            <Field
              key={k}
              path={`search.weights.${k}`}
              label={k[0].toUpperCase() + k.slice(1)}
              showSource={false}
              hint={totalW > 0 ? `${Math.round((100 * (Number(weights[k]) || 0)) / totalW)}% of the score` : "—"}
            >
              {(id) => <NumberInput path={`search.weights.${k}`} id={id} className="w-16" />}
            </Field>
          ))}
        </div>
      </div>

      <Field path="search.levels" label="Levels" hint="Titles at these levels score full marks for seniority.">
        {() => <MultiCheck path="search.levels" options={LEVELS.map((l) => [l, l[0].toUpperCase() + l.slice(1)])} />}
      </Field>
      <div className="flex flex-wrap gap-x-8">
        <Field path="search.years_experience" label="Years of experience" hint="Empty = counted from the CV.">
          {(id) => <NumberInput path="search.years_experience" id={id} placeholder="from CV" />}
        </Field>
        <Field path="search.max_age_days" label="Oldest posting" hint="Days; a hard filter. Empty = no limit.">
          {(id) => <NumberInput path="search.max_age_days" id={id} placeholder="none" />}
        </Field>
      </div>
      <Field path="search.employment_types" label="Employment types" hint="Others are rejected.">
        {() => <EmploymentChecks />}
      </Field>
      <Field path="search.target_titles" label="Target titles" hint="Empty = the job titles in your CV.">
        {(id) => <ListInput path="search.target_titles" id={id} />}
      </Field>
      <Field path="search.remote_only" label="Remote only" hint="On-site and hybrid jobs are rejected.">
        {() => <RemoteOnly />}
      </Field>
      <Field
        path="search.onsite_locations"
        label="On-site places"
        hint="Besides Kenya, cities or countries where on-site or hybrid jobs suit you."
      >
        {(id) => <ListInput path="search.onsite_locations" id={id} />}
      </Field>
      <Field path="search.blocked_titles" label="Blocked titles" hint="A title with one of these is rejected.">
        {(id) => <ListInput path="search.blocked_titles" id={id} />}
      </Field>
      <Field path="search.blocked_keywords" label="Blocked keywords" hint="A posting with one of these is rejected.">
        {(id) => <ListInput path="search.blocked_keywords" id={id} />}
      </Field>
      <Field path="search.skip_companies" label="Companies to skip">
        {(id) => <ListInput path="search.skip_companies" id={id} />}
      </Field>
      <Field path="search.extra_skills" label="Extra skills" hint="Counted as if they were in the CV.">
        {(id) => <ListInput path="search.extra_skills" id={id} />}
      </Field>
      <Field path="search.ignore_skills" label="Ignored skills" hint="CV skills not to count.">
        {(id) => <ListInput path="search.ignore_skills" id={id} />}
      </Field>
    </Section>
  );
}

function ThresholdSlider() {
  const f = useField<number>("search.threshold");
  return (
    <input
      type="range"
      min={0}
      max={100}
      value={Number.isFinite(f.value) ? f.value : 0}
      onChange={(e) => f.set(Number(e.target.value))}
      aria-label="Threshold slider"
      className="w-64 accent-accent"
    />
  );
}

function PreviewLine({
  preview,
  loading,
  error,
  threshold,
  savedThreshold,
}: {
  preview?: components["schemas"]["SearchPreview"];
  loading: boolean;
  error?: string;
  threshold: number;
  savedThreshold: number;
}) {
  if (error) return <p className="pb-2 text-xs text-danger">Couldn&apos;t preview: {error}</p>;
  if (!preview)
    return (
      <p className="pb-2 text-xs text-fg-muted">
        <Spinner className="mr-1.5" />
        Rescoring the last 7 days…
      </p>
    );
  const t = Number.isFinite(threshold) ? threshold : 0;
  const queued = preview.scores.filter((s) => s >= t).length;
  const before = preview.scores.filter((s) => s >= savedThreshold).length;
  // A strip of every score, so the gap the threshold falls in is visible.
  return (
    <div className="pb-2" data-testid="threshold-preview">
      <p className="text-xs">
        <strong className="font-mono tabular-nums">{queued}</strong> of {preview.jobs} jobs ingested in the last{" "}
        {preview.days} days would be queued at {t}
        {t !== savedThreshold && (
          <span className="text-fg-muted">
            {" "}
            ({before} at the saved {savedThreshold})
          </span>
        )}
        .{" "}
        <span className="text-fg-muted">
          {preview.hard_filtered} rejected by hard filters whatever the threshold.
          {loading && <Spinner className="ml-1.5" />}
        </span>
      </p>
      {preview.scores.length > 0 && (
        <div className="relative mt-1 h-3 w-full max-w-md rounded bg-bg-subtle" aria-hidden>
          {preview.scores.map((s, i) => (
            <span
              key={i}
              className={cn("absolute top-0 h-3 w-px", s >= t ? "bg-accent" : "bg-fg-muted/40")}
              style={{ left: `${s}%` }}
            />
          ))}
          <span className="absolute -top-0.5 h-4 w-0.5 bg-fg" style={{ left: `${t}%` }} />
        </div>
      )}
    </div>
  );
}

function MultiCheck({ path, options }: { path: string; options: (readonly [string, string])[] }) {
  const f = useField<string[]>(path);
  const on = new Set(f.value ?? []);
  return (
    <div className="flex flex-wrap gap-4">
      {options.map(([v, label]) => (
        <Checkbox
          key={v}
          label={label}
          checked={on.has(v)}
          onChange={(c) => f.set(options.map(([o]) => o).filter((o) => (o === v ? c : on.has(o))))}
        />
      ))}
    </div>
  );
}

function RemoteOnly() {
  const f = useField<boolean>("search.remote_only");
  return <Checkbox label="Only remote jobs" checked={!!f.value} onChange={(c) => f.set(c)} />;
}

function EmploymentChecks() {
  const f = useField<Record<string, boolean>>("search.employment_types");
  return (
    <div className="flex flex-wrap gap-4">
      {EMPLOYMENT.map(([k, label]) => (
        <Checkbox
          key={k}
          label={label}
          checked={f.value?.[k] ?? true}
          onChange={(c) => f.set({ ...f.value, [k]: c })}
        />
      ))}
    </div>
  );
}

// --- companies -----------------------------------------------------------------------

const PLATFORMS = ["greenhouse", "lever", "ashby", "workable"] as const;
type Platform = (typeof PLATFORMS)[number];
type Row = CompanyBoard & { platform: Platform; index: number };

export function CompaniesSection() {
  const f = useField<Record<Platform, CompanyBoard[] | undefined>>("companies");
  const rows: Row[] = PLATFORMS.flatMap((p) => (f.value[p] ?? []).map((b, index) => ({ ...b, platform: p, index })));
  const boards = (p: Platform) => [...(f.value[p] ?? [])];

  const update = (row: Row, patch: Partial<CompanyBoard>) => {
    const list = boards(row.platform);
    list[row.index] = { ...list[row.index], ...patch };
    f.set({ ...f.value, [row.platform]: list });
  };
  const remove = (row: Row) =>
    f.set({ ...f.value, [row.platform]: boards(row.platform).filter((_, i) => i !== row.index) });
  const move = (row: Row, platform: Platform) => {
    const from = boards(row.platform).filter((_, i) => i !== row.index);
    const { slug, name } = row;
    const next = { ...f.value, [row.platform]: from };
    f.set({ ...next, [platform]: [...(next[platform] ?? []), { slug, name }] });
  };
  const add = () => f.set({ ...f.value, greenhouse: [...boards("greenhouse"), { slug: "", name: null }] });

  return (
    <Section
      title="Companies"
      intro="Company job boards the greenhouse, lever, ashby and workable sources watch. The slug is the part of the board URL after the platform's domain."
    >
      <Field path="companies" label={`Boards (${rows.length})`} hint="Check fetches the board once.">
        {() => (
          <div>
            {rows.length > 0 && (
              // On a phone each company is a small card: platform and slug, then the name.
              <Table className="max-sm:block">
                <THead className="max-sm:hidden">
                  <tr>
                    <Th>Platform</Th>
                    <Th>Slug</Th>
                    <Th className="w-full">Company</Th>
                    <Th />
                  </tr>
                </THead>
                <TBody className="max-sm:block">
                  {rows.map((r) => (
                    <CompanyRow
                      key={`${r.platform}-${r.index}`}
                      row={r}
                      onChange={(p) => update(r, p)}
                      onMove={(p) => move(r, p)}
                      onRemove={() => remove(r)}
                    />
                  ))}
                </TBody>
              </Table>
            )}
            <Button size="sm" className="mt-2" onClick={add}>
              Add company
            </Button>
          </div>
        )}
      </Field>
    </Section>
  );
}

function CompanyRow({
  row,
  onChange,
  onMove,
  onRemove,
}: {
  row: Row;
  onChange: (p: Partial<CompanyBoard>) => void;
  onMove: (p: Platform) => void;
  onRemove: () => void;
}) {
  const { errors } = useForm();
  const check = useCheckCompany();
  const [result, setResult] = useState<{ slug: string; platform: string; r: CompanyCheck } | null>(null);
  const error =
    errors[`companies.${row.platform}.${row.index}.slug`] ?? errors[`companies.${row.platform}.${row.index}`];
  // A result is about the slug it was run on.
  const shown = result && result.slug === row.slug && result.platform === row.platform ? result.r : null;
  const label = row.name || row.slug || "new company";

  return (
    <Tr data-company={row.slug} className="max-sm:flex max-sm:h-auto max-sm:flex-wrap max-sm:gap-1 max-sm:py-2">
      <Td className="max-sm:px-0">
        <select
          className={cn(inputCls, "font-sans")}
          value={row.platform}
          onChange={(e) => onMove(e.target.value as Platform)}
          aria-label={`Platform for ${label}`}
        >
          {PLATFORMS.map((p) => (
            <option key={p} value={p}>
              {sourceLabel(p)}
            </option>
          ))}
        </select>
      </Td>
      <Td className="max-sm:min-w-0 max-sm:flex-1 max-sm:px-0">
        <input
          className={cn(inputCls, "w-40 max-sm:w-full")}
          value={row.slug}
          onChange={(e) => onChange({ slug: e.target.value.trim() })}
          aria-label={`Slug for ${label}`}
          aria-invalid={!!error || undefined}
        />
        {error && (
          <p role="alert" className="text-xs text-danger">
            {error}
          </p>
        )}
      </Td>
      <Td className="max-w-0 max-sm:order-last max-sm:w-full max-sm:max-w-none max-sm:px-0 max-sm:whitespace-normal">
        <input
          className={cn(inputCls, "w-full font-sans")}
          value={row.name ?? ""}
          placeholder={row.slug || "Name"}
          onChange={(e) => onChange({ name: e.target.value || null })}
          aria-label={`Company name for ${label}`}
        />
        {check.isError && <p className="text-xs text-danger">{check.error.message}</p>}
        {shown && (
          <p className={cn("text-xs", shown.ok ? "text-ok" : "text-danger")} data-testid="company-check">
            {shown.detail}
            {shown.ok && shown.company && !row.name && (
              <button className="ml-2 underline" onClick={() => onChange({ name: shown.company })}>
                Use &ldquo;{shown.company}&rdquo;
              </button>
            )}
          </p>
        )}
      </Td>
      <Td className="whitespace-nowrap max-sm:px-0">
        <Button
          size="sm"
          variant="ghost"
          disabled={!row.slug || !!error || check.isPending}
          onClick={() =>
            check.mutate(
              { platform: row.platform, slug: row.slug },
              { onSuccess: (r) => setResult({ slug: row.slug, platform: row.platform, r }) },
            )
          }
        >
          {check.isPending && <Spinner className="mr-1" />}
          Check
        </Button>
        <Button size="sm" variant="ghost" className="text-fg-muted" onClick={onRemove} aria-label={`Remove ${label}`}>
          ✕
        </Button>
      </Td>
    </Tr>
  );
}

// --- auto-tailor, alerts, resume -----------------------------------------------------

export function AutoTailorSection() {
  return (
    <Section
      title="Auto-tailor"
      intro="After each scheduled run, the best new queued jobs are tailored with Groq so they're ready to review."
    >
      <Field path="auto_tailor.top_n" label="Jobs per day" hint="0 turns auto-tailoring off.">
        {(id) => <NumberInput path="auto_tailor.top_n" id={id} />}
      </Field>
      <Field
        path="auto_tailor.daily_token_limit"
        label="Daily token limit"
        hint="Stop tailoring automatically before Groq's daily limit. 0 = no check."
      >
        {(id) => <NumberInput path="auto_tailor.daily_token_limit" id={id} className="w-32" />}
      </Field>
    </Section>
  );
}

export function AlertsSection() {
  return (
    <Section
      title="Alert emails"
      intro="The alerts source reads job alert emails from one mailbox label, read-only. The login is in .env (see Connections)."
    >
      <Field path="alerts.label" label="Label" hint="The IMAP folder or Gmail label the alerts are filed under.">
        {(id) => <TextInput path="alerts.label" id={id} />}
      </Field>
      <div className="flex flex-wrap gap-x-8">
        <Field path="alerts.lookback_days" label="Look back" hint="Days of mail read each run.">
          {(id) => <NumberInput path="alerts.lookback_days" id={id} />}
        </Field>
        <Field path="alerts.max_descriptions" label="Posting pages" hint="Fetched per run, for full descriptions.">
          {(id) => <NumberInput path="alerts.max_descriptions" id={id} />}
        </Field>
      </div>
    </Section>
  );
}

export function ResumeSection() {
  const f = useField<string>("resume.page_size");
  return (
    <Section title="Resume output" intro="How tailored resumes are rendered to PDF. Applies to the next render.">
      <div className="flex flex-wrap gap-x-8">
        <Field path="resume.page_size" label="Page size">
          {(id) => (
            <select
              id={id}
              className={cn(inputCls, "font-sans")}
              value={f.value}
              onChange={(e) => f.set(e.target.value)}
            >
              <option value="A4">A4</option>
              <option value="Letter">Letter</option>
            </select>
          )}
        </Field>
        <Field path="resume.max_pages" label="Page limit" hint="Longer PDFs get a warning.">
          {(id) => <NumberInput path="resume.max_pages" id={id} />}
        </Field>
      </div>
      <Field
        path="resume.omit_skill_groups"
        label="Skill groups to leave out"
        hint="CV skill categories, one per line."
      >
        {(id) => <ListInput path="resume.omit_skill_groups" id={id} />}
      </Field>
    </Section>
  );
}

// --- connections ---------------------------------------------------------------------

export function ConnectionsSection() {
  const secrets = useSecrets();
  return (
    <Section
      title="Connections"
      intro="Your own Groq key and alerts mailbox. They are stored encrypted and never shown again, only whether they are set."
    >
      {secrets.isPending ? (
        <p className="py-2 text-xs text-fg-muted">
          <Spinner className="mr-1.5" />
          Loading…
        </p>
      ) : secrets.isError ? (
        <p className="py-2 text-xs text-danger">Couldn&apos;t load: {secrets.error.message}</p>
      ) : (
        <>
          {!secrets.data.can_save && (
            <p className="py-2 text-xs text-danger">
              Saving is off until SECRETS_KEY is set in the server&apos;s .env (ask whoever runs Apta).
            </p>
          )}
          <GroqKey s={secrets.data} />
          <Mailbox s={secrets.data} />
        </>
      )}
    </Section>
  );
}

function groqStatus(g: SecretsRead["groq"]): string {
  const used = `${g.used_24h.toLocaleString()} tokens used in the last 24 hours`;
  if (g.source === "own") return `Using your own key; ${used}.`;
  if (g.source === "none") return "No key: tailoring won't work until Apta's key is set or you add one.";
  if (g.daily_tokens) return `Using Apta's key: ${used} of your ${g.daily_tokens.toLocaleString()} a day.`;
  return `Using Apta's key; ${used}. You don't need your own.`;
}

function GroqKey({ s }: { s: SecretsRead }) {
  const save = useSaveSecret();
  const [key, setKey] = useState("");
  return (
    <div className="space-y-2 border-b border-border py-3" data-testid="groq-key">
      <p className="font-medium">Groq</p>
      <p role="note" className={cn("text-xs", s.groq.source === "none" ? "text-danger" : "text-fg-muted")}>
        {groqStatus(s.groq)}
      </p>
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate({ kind: "groq", api_key: key.trim() }, { onSuccess: () => setKey("") });
        }}
      >
        <label className="sr-only" htmlFor="groq-key">
          Your Groq API key
        </label>
        <input
          id="groq-key"
          type="password"
          autoComplete="off"
          placeholder={
            s.groq.own_key
              ? "Saved; type a new one to replace it"
              : s.groq.source === "none"
                ? "gsk_… (from console.groq.com/keys)"
                : "Optional: gsk_…"
          }
          className={cn(inputCls, "w-80")}
          value={key}
          onChange={(e) => setKey(e.target.value)}
        />
        <Button size="sm" type="submit" disabled={!s.can_save || key.trim().length < 8 || save.isPending}>
          Save key
        </Button>
        {s.groq.own_key && (
          <Button
            size="sm"
            variant="ghost"
            disabled={save.isPending}
            onClick={() => save.mutate({ kind: "groq", remove: true })}
          >
            Remove my key
          </Button>
        )}
      </form>
      {save.isError && <p className="text-xs text-danger">{save.error.message}</p>}
      <ConnectionTestRow which="groq" label="Groq" hint="Looks the model up with your key. Uses no tokens." />
    </div>
  );
}

function Mailbox({ s }: { s: SecretsRead }) {
  const save = useSaveSecret();
  const saved = s.imap.source === "saved";
  const [form, setForm] = useState({
    host: saved ? s.imap.host : "imap.gmail.com",
    port: saved ? s.imap.port : 993,
    user: saved ? s.imap.user : "",
    password: "",
  });
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, [k]: k === "port" ? Number(e.target.value) : e.target.value }));
  const status =
    s.imap.source === "saved"
      ? `Reading ${s.imap.user} on ${s.imap.host}.`
      : s.imap.source === "env"
        ? `Reading ${s.imap.user} on ${s.imap.host} (from .env).`
        : "Not set up: the alerts source finds nothing until you add a mailbox.";
  const needsPassword = !saved && !form.password;
  return (
    <div className="space-y-2 py-3" data-testid="mailbox">
      <p className="font-medium">Alerts mailbox</p>
      <p role="note" className="text-xs text-fg-muted">
        {status} Use a mailbox that receives your job alert emails, with an app password, and a label for them (Alerts,
        below).
      </p>
      <form
        className="grid max-w-xl grid-cols-[8rem_minmax(0,1fr)] items-center gap-2 text-xs max-sm:grid-cols-1 max-sm:gap-1"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate(
            { kind: "imap", body: { ...form, password: form.password || null } },
            { onSuccess: () => setForm((f) => ({ ...f, password: "" })) },
          );
        }}
      >
        <label htmlFor="imap-host">IMAP host</label>
        <input id="imap-host" className={cn(inputCls, "w-64")} value={form.host} onChange={set("host")} />
        <label htmlFor="imap-port">Port</label>
        <input id="imap-port" type="number" className={cn(inputCls, "w-24")} value={form.port} onChange={set("port")} />
        <label htmlFor="imap-user">Login</label>
        <input
          id="imap-user"
          autoComplete="off"
          className={cn(inputCls, "w-64")}
          value={form.user}
          onChange={set("user")}
        />
        <label htmlFor="imap-password">App password</label>
        <input
          id="imap-password"
          type="password"
          autoComplete="new-password"
          placeholder={saved && s.imap.password_set ? "Saved; leave empty to keep it" : ""}
          className={cn(inputCls, "w-64")}
          value={form.password}
          onChange={set("password")}
        />
        <span />
        <div className="flex gap-2">
          <Button
            size="sm"
            type="submit"
            disabled={!s.can_save || !form.host || !form.user || needsPassword || save.isPending}
          >
            Save mailbox
          </Button>
          {saved && (
            <Button
              size="sm"
              variant="ghost"
              disabled={save.isPending}
              onClick={() => save.mutate({ kind: "imap", remove: true })}
            >
              Remove
            </Button>
          )}
        </div>
      </form>
      {save.isError && <p className="text-xs text-danger">{save.error.message}</p>}
      <ConnectionTestRow which="imap" label="Alerts mailbox" hint="Logs in and opens the label, read-only." />
    </div>
  );
}

function ConnectionTestRow({ which, label, hint }: { which: "groq" | "imap"; label: string; hint: string }) {
  const test = useTestConnection();
  const r: ConnectionTest | undefined = test.data;
  return (
    <div className="flex items-start gap-3 py-2" data-testid={`test-${which}`}>
      <div className="w-40">
        <p className="font-medium">{label}</p>
        <p className="text-xs text-fg-muted">{hint}</p>
      </div>
      <Button size="sm" disabled={test.isPending} onClick={() => test.mutate(which)}>
        {test.isPending && <Spinner className="mr-1" />}
        Test {label}
      </Button>
      {test.isError && <p className="text-xs text-danger">{test.error.message}</p>}
      {r && !test.isPending && (
        <p role="status" className={cn("text-xs", r.ok ? "text-ok" : "text-danger")}>
          {r.ok ? "✓ " : "✕ "}
          {r.detail}
          {r.latency_ms > 0 && <span className="ml-1 text-fg-muted">({r.latency_ms} ms)</span>}
        </p>
      )}
    </div>
  );
}
