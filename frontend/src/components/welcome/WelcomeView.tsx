"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { EditPanel, type Editing } from "@/components/settings/cv/CvSection";
import { normalizeCv } from "@/components/settings/cv/CvEditor";
import { inputCls } from "@/components/settings/form";
import { Button, cn, StatePanel, useToast } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { importCvFile, keys, useActiveCv, useIngestNow, useOnboarding, useSaveOnboarding } from "@/lib/queries";
import type { Level, MasterCVData, OnboardingAnswers } from "@/lib/types";

/** Set when the user skips the wizard, so the queue stops sending them here. */
export const SKIP_KEY = "apta.welcome.skipped";

const LEVELS: { value: Level; label: string }[] = [
  { value: "intern", label: "Intern" },
  { value: "junior", label: "Junior" },
  { value: "mid", label: "Mid" },
  { value: "senior", label: "Senior" },
  { value: "lead", label: "Lead" },
];
const PLATFORMS = ["greenhouse", "lever", "ashby", "workable"] as const;
type Platform = (typeof PLATFORMS)[number];
type CompanyRow = { platform: Platform; slug: string };

const lines = (t: string) =>
  t
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean);

/**
 * First run: the CV from a PDF or Word file (checked in the CV form), then a few plain
 * answers saved as the search, then the first fetch. No JSON, terminal or README.
 */
export function WelcomeView() {
  const router = useRouter();
  const active = useActiveCv();
  const [step, setStep] = useState<"cv" | "search">("cv");

  const skip = () => {
    window.localStorage.setItem(SKIP_KEY, "1");
    router.push("/");
  };

  return (
    <main className="mx-auto w-full max-w-5xl px-6 py-6">
      <div className="flex items-baseline gap-3">
        <h1 className="text-lg font-semibold">Welcome to Apta</h1>
        <ol className="flex gap-3 text-xs text-fg-muted" aria-label="Steps">
          <li className={cn(step === "cv" && "font-medium text-fg")} aria-current={step === "cv" ? "step" : undefined}>
            1. Your CV
          </li>
          <li
            className={cn(step === "search" && "font-medium text-fg")}
            aria-current={step === "search" ? "step" : undefined}
          >
            2. What you&apos;re looking for
          </li>
        </ol>
        <Button size="sm" variant="ghost" className="ml-auto" onClick={skip}>
          Skip for now
        </Button>
      </div>

      {active.isPending ? (
        <StatePanel loading title="Loading…" />
      ) : active.isError ? (
        <StatePanel tone="danger" title="Couldn't reach the API.">
          {active.error.message}
        </StatePanel>
      ) : step === "cv" ? (
        <CvStep hasCv={!!active.data} cvVersion={active.data?.version} onDone={() => setStep("search")} />
      ) : (
        <SearchStep onBack={() => setStep("cv")} />
      )}
    </main>
  );
}

// --- step 1: the CV ------------------------------------------------------------------

function CvStep({ hasCv, cvVersion, onDone }: { hasCv: boolean; cvVersion?: number; onDone: () => void }) {
  const toast = useToast();
  const qc = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [reading, setReading] = useState<string | null>(null);
  const [editing, setEditing] = useState<Editing | null>(null);
  const saveRef = useRef<(() => void) | null>(null);

  const read = async (file: File) => {
    setReading(file.name);
    try {
      const res = await importCvFile(file);
      const data = normalizeCv(res.data as unknown as MasterCVData);
      setEditing({
        fromLabel: "nothing",
        base: data,
        draft: data,
        label: `From ${file.name}`.slice(0, 120),
        activate: true,
        source: "read",
        notes: res.warnings,
      });
    } catch (e) {
      toast(`Couldn't read ${file.name}: ${(e as Error).message}`, "error");
    } finally {
      setReading(null);
    }
  };

  if (editing)
    return (
      <div className="mt-4">
        <p className="mb-2 text-sm">
          Here&apos;s what was read from your CV. Fix anything that&apos;s wrong or missing, then save it. Drafts are
          tailored only from what you save here.
        </p>
        <EditPanel
          editing={editing}
          setEditing={setEditing}
          saveRef={saveRef}
          visible
          onSaved={() => {
            setEditing(null);
            // The suggested titles and level come from the CV just saved: drop the cached
            // answer so the next step waits for them instead of starting from stale ones.
            qc.removeQueries({ queryKey: keys.onboarding });
            onDone();
          }}
          onDiscard={() => setEditing(null)}
        />
      </div>
    );

  return (
    <section aria-label="Your CV" className="mt-6 max-w-xl">
      <h2 className="text-sm font-semibold">Your CV</h2>
      <p className="mt-1 text-sm text-fg-muted">
        Upload the CV you already have, as a PDF or Word (.docx) file. It&apos;s read into a form for you to check;
        nothing is saved until you do.
      </p>
      {hasCv && (
        <p className="mt-2 text-sm" data-testid="welcome-has-cv">
          You already have a CV (v{cvVersion}). Upload a new one, or keep it and continue.
        </p>
      )}
      <div className="mt-4 flex gap-2">
        <Button variant={hasCv ? "default" : "primary"} disabled={!!reading} onClick={() => input.current?.click()}>
          {reading ? `Reading ${reading}…` : "Upload PDF or Word…"}
        </Button>
        {hasCv && (
          <Button variant="primary" onClick={onDone}>
            Keep it and continue
          </Button>
        )}
      </div>
      {reading && <p className="mt-2 text-xs text-fg-muted">This takes up to a minute.</p>}
      <input
        ref={input}
        type="file"
        accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        className="hidden"
        aria-label="Upload a CV as PDF or Word"
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f) void read(f);
        }}
      />
    </section>
  );
}

// --- step 2: the search --------------------------------------------------------------

function SearchStep({ onBack }: { onBack: () => void }) {
  const onboarding = useOnboarding();
  if (onboarding.isPending) return <StatePanel loading title="Loading suggestions…" />;
  if (onboarding.isError)
    return (
      <StatePanel tone="danger" title="Couldn't load the suggestions.">
        {onboarding.error.message}
      </StatePanel>
    );
  return <SearchForm suggested={onboarding.data.suggested} hasMailbox={onboarding.data.has_mailbox} onBack={onBack} />;
}

function SearchForm({
  suggested,
  hasMailbox,
  onBack,
}: {
  suggested: { titles: string[]; levels: Level[]; remote_only: boolean; onsite_locations: string[] };
  hasMailbox: boolean;
  onBack: () => void;
}) {
  const router = useRouter();
  const toast = useToast();
  const save = useSaveOnboarding();
  const run = useIngestNow();
  const [titles, setTitles] = useState(suggested.titles.join("\n"));
  const [levels, setLevels] = useState<Level[]>(suggested.levels);
  const [remoteOnly, setRemoteOnly] = useState(suggested.remote_only);
  const [places, setPlaces] = useState(suggested.onsite_locations.join("\n"));
  const [companies, setCompanies] = useState<CompanyRow[]>([]);
  const [errors, setErrors] = useState<Record<string, string>>({});

  const answers = (): OnboardingAnswers => {
    const byPlatform: Record<Platform, { slug: string }[]> = { greenhouse: [], lever: [], ashby: [], workable: [] };
    for (const c of companies) if (c.slug.trim()) byPlatform[c.platform].push({ slug: c.slug.trim() });
    return {
      titles: lines(titles),
      levels,
      remote_only: remoteOnly,
      onsite_locations: remoteOnly ? [] : lines(places),
      companies: byPlatform,
    };
  };

  const submit = () => {
    const a = answers();
    const local: Record<string, string> = {};
    if (!a.titles.length) local.titles = "Add at least one job title.";
    if (!a.levels.length) local.levels = "Pick at least one level.";
    setErrors(local);
    if (Object.keys(local).length) return;
    save.mutate(a, {
      onSuccess: () =>
        run.mutate(undefined, {
          onSuccess: () => {
            toast("Saved. The first search has started; new jobs land in the queue.", "ok");
            router.push("/ingest");
          },
          onError: (e) => {
            toast(`Saved, but the first search didn't start: ${e.message}`, "error");
            router.push("/ingest");
          },
        }),
      onError: (e) => {
        const errs: Record<string, string> = {};
        if (e instanceof ApiError && e.status === 422 && Array.isArray(e.detail))
          for (const d of e.detail as { loc?: unknown[]; msg?: string }[]) {
            const key = String(d.loc?.[1] ?? "_");
            errs[key] ??= d.msg ?? "Invalid.";
          }
        setErrors(errs);
        toast(`Not saved: ${e.message}`, "error");
      },
    });
  };

  const busy = save.isPending || run.isPending;
  const err = (k: string) =>
    errors[k] && (
      <p className="mt-1 text-xs text-danger" role="alert">
        {errors[k]}
      </p>
    );

  return (
    <section aria-label="What you're looking for" className="mt-6 grid max-w-xl gap-5 text-sm">
      <div>
        <label htmlFor="w-titles" className="font-medium">
          Job titles
        </label>
        <p className="text-xs text-fg-muted">One per line. Postings are matched on these words.</p>
        <textarea
          id="w-titles"
          rows={3}
          className={cn(inputCls, "mt-1 h-auto w-full py-1 leading-5")}
          placeholder={"Data Analyst\nBusiness Intelligence Analyst"}
          value={titles}
          onChange={(e) => setTitles(e.target.value)}
        />
        {err("titles")}
      </div>

      <fieldset>
        <legend className="font-medium">Level</legend>
        <div className="mt-1 flex flex-wrap gap-3">
          {LEVELS.map((l) => (
            <label key={l.value} className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={levels.includes(l.value)}
                onChange={(e) =>
                  setLevels((ls) => (e.target.checked ? [...ls, l.value] : ls.filter((x) => x !== l.value)))
                }
              />
              {l.label}
            </label>
          ))}
        </div>
        {err("levels")}
      </fieldset>

      <fieldset>
        <legend className="font-medium">Where</legend>
        <p className="text-xs text-fg-muted">
          Remote jobs open to Kenya are always included, and so are on-site and hybrid jobs in Kenya unless you want
          remote only.
        </p>
        <label className="mt-1 inline-flex items-center gap-1.5">
          <input type="checkbox" checked={remoteOnly} onChange={(e) => setRemoteOnly(e.target.checked)} />
          Remote only
        </label>
        {!remoteOnly && (
          <div className="mt-2">
            <label htmlFor="w-places" className="text-xs">
              Other cities or countries where you&apos;d work on-site (optional)
            </label>
            <textarea
              id="w-places"
              rows={2}
              className={cn(inputCls, "mt-1 h-auto w-full py-1 leading-5")}
              placeholder="One per line"
              value={places}
              onChange={(e) => setPlaces(e.target.value)}
            />
            {err("onsite_locations")}
          </div>
        )}
      </fieldset>

      <fieldset>
        <legend className="font-medium">Companies to watch (optional)</legend>
        <p className="text-xs text-fg-muted">
          Companies whose careers page runs on Greenhouse, Lever, Ashby or Workable. The name is the last part of the
          page&apos;s address, e.g. &quot;stripe&quot; in boards.greenhouse.io/stripe. You can add more later in
          Settings.
        </p>
        <div className="mt-1 grid gap-1.5">
          {companies.map((c, i) => (
            <div key={i} className="flex gap-1.5">
              <select
                aria-label={`Company ${i + 1} platform`}
                className={cn(inputCls, "w-32")}
                value={c.platform}
                onChange={(e) =>
                  setCompanies((cs) => cs.map((x, j) => (j === i ? { ...x, platform: e.target.value as Platform } : x)))
                }
              >
                {PLATFORMS.map((p) => (
                  <option key={p} value={p}>
                    {p[0].toUpperCase() + p.slice(1)}
                  </option>
                ))}
              </select>
              <input
                aria-label={`Company ${i + 1} name`}
                className={cn(inputCls, "w-56")}
                value={c.slug}
                onChange={(e) => setCompanies((cs) => cs.map((x, j) => (j === i ? { ...x, slug: e.target.value } : x)))}
              />
              <Button size="sm" variant="ghost" onClick={() => setCompanies((cs) => cs.filter((_, j) => j !== i))}>
                Remove
              </Button>
            </div>
          ))}
          <div>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setCompanies((cs) => [...cs, { platform: "greenhouse", slug: "" }])}
            >
              Add a company
            </Button>
          </div>
        </div>
        {err("companies")}
      </fieldset>

      {hasMailbox && (
        <p className="text-xs text-fg-muted">Your job-alert mailbox is connected, so alert emails are read too.</p>
      )}
      {err("_")}

      <div className="flex gap-2">
        <Button variant="ghost" onClick={onBack} disabled={busy}>
          Back
        </Button>
        <Button variant="primary" onClick={submit} disabled={busy}>
          {busy ? "Saving…" : "Save and find jobs"}
        </Button>
      </div>
    </section>
  );
}
