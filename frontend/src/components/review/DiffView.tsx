"use client";

// Compare one revision with the one before it: the summary, bullets, skills
// and cover letter, with reworded text diffed word by word.

import { useMemo } from "react";

import { cn } from "@/components/ui";
import { diffList, diffWords, similarity, type ListChange } from "@/lib/diff";
import type { MasterCVData, TailoredContent, TailoredSection } from "@/lib/types";

import { cvIndex } from "./DraftPane";

const ADD = "bg-ok/15 text-ok";
const DEL = "bg-danger/10 text-danger line-through decoration-danger/60";

function Words({ before, after }: { before: string; after: string }) {
  return (
    <>
      {diffWords(before, after).map((o, i) =>
        o.op === "eq" ? (
          <span key={i}>{o.value}</span>
        ) : o.op === "add" ? (
          <ins key={i} className={cn(ADD, "no-underline")}>
            {o.value}
          </ins>
        ) : (
          <del key={i} className={DEL}>
            {o.value}
          </del>
        ),
      )}
    </>
  );
}

/** Below this share of common words, a reworded bullet reads better as old line + new line. */
const INLINE_MIN_SIMILARITY = 0.5;

function Line({ change }: { change: ListChange<string> }) {
  if (change.op === "change" && similarity(change.before, change.after) < INLINE_MIN_SIMILARITY) {
    return (
      <>
        <Line change={{ op: "del", value: change.before }} />
        <Line change={{ op: "add", value: change.after }} />
      </>
    );
  }
  const mark = { eq: " ", add: "+", del: "−", change: "~" }[change.op];
  return (
    <li className="flex gap-2" data-diff={change.op}>
      <span aria-hidden className="w-3 shrink-0 text-center font-mono text-fg-muted">
        {mark}
      </span>
      <span className={cn("flex-1 leading-relaxed", change.op === "eq" && "text-fg-muted")}>
        {change.op === "change" ? (
          <Words before={change.before} after={change.after} />
        ) : change.op === "add" ? (
          <ins className={cn(ADD, "no-underline")}>{change.value}</ins>
        ) : change.op === "del" ? (
          <del className={DEL}>{change.value}</del>
        ) : (
          change.value
        )}
      </span>
    </li>
  );
}

type SectionDiff = { ref: string; state: "eq" | "add" | "del" | "change"; lines: ListChange<string>[] };

function diffSections(a: TailoredSection[] = [], b: TailoredSection[] = []): SectionDiff[] {
  const before = new Map(a.map((s) => [s.ref_id, s.bullets.map((x) => x.text)]));
  const after = new Map(b.map((s) => [s.ref_id, s.bullets.map((x) => x.text)]));
  // The new revision's order, then sections it dropped.
  const refs = [...after.keys(), ...[...before.keys()].filter((r) => !after.has(r))];
  return refs.map((ref) => {
    const lines = diffList(before.get(ref) ?? [], after.get(ref) ?? []);
    const state = !before.has(ref)
      ? "add"
      : !after.has(ref)
        ? "del"
        : lines.every((l) => l.op === "eq")
          ? "eq"
          : "change";
    return { ref, state, lines };
  });
}

export function DiffView({
  before,
  after,
  beforeRev,
  afterRev,
  instructions,
  cv,
}: {
  before: TailoredContent;
  after: TailoredContent;
  beforeRev: number;
  afterRev: number;
  /** The instruction the newer revision was regenerated with, if any. */
  instructions?: string | null;
  cv: MasterCVData | undefined;
}) {
  const index = useMemo(() => cvIndex(cv), [cv]);
  const exp = useMemo(() => diffSections(before.experience, after.experience), [before, after]);
  const proj = useMemo(() => diffSections(before.projects, after.projects), [before, after]);
  const skillsBefore = before.skills_to_emphasize ?? [];
  const skillsAfter = after.skills_to_emphasize ?? [];
  const changedBullets = [...exp, ...proj].reduce((n, s) => n + s.lines.filter((l) => l.op !== "eq").length, 0);

  const sections = (kind: "experience" | "projects", list: SectionDiff[]) =>
    list.map((s) => {
      const src = index[kind].get(s.ref);
      return (
        <section key={s.ref} className="mb-4" data-section={`${kind}/${s.ref}`}>
          <h4 className={cn("font-medium", s.state === "add" && "text-ok", s.state === "del" && "text-danger")}>
            {src?.heading ?? s.ref}
            {src?.sub && <span className="ml-2 font-normal text-fg-muted">{src.sub}</span>}
            {s.state === "add" && <span className="ml-2 text-xs">(added)</span>}
            {s.state === "del" && <span className="ml-2 text-xs">(dropped)</span>}
          </h4>
          <ul className="mt-1 grid gap-0.5">
            {s.lines.map((l, i) => (
              <Line key={i} change={l} />
            ))}
          </ul>
        </section>
      );
    });

  return (
    <div className="p-4" data-diff-view>
      <p className="mb-3 text-xs text-fg-muted">
        r{beforeRev} → r{afterRev}: match {before.match_score} →{" "}
        <strong className="text-fg">{after.match_score}</strong>
        {" · "}
        {changedBullets} bullet {changedBullets === 1 ? "change" : "changes"}
        {instructions && (
          <>
            {" · "}instruction: <q className="text-fg">{instructions}</q>
          </>
        )}
      </p>
      <Heading>Summary</Heading>
      <p className="mb-4 leading-relaxed">
        <Words before={before.summary} after={after.summary} />
      </p>
      <Heading>Experience</Heading>
      {sections("experience", exp)}
      {proj.length > 0 && (
        <>
          <Heading>Projects</Heading>
          {sections("projects", proj)}
        </>
      )}
      {(skillsBefore.length > 0 || skillsAfter.length > 0) && (
        <>
          <Heading>Skills to emphasise</Heading>
          <p className="mb-4 flex flex-wrap gap-1 text-xs">
            {skillsAfter.map((s) => (
              <span
                key={s}
                className={cn(
                  "rounded border px-1.5",
                  skillsBefore.includes(s) ? "border-border" : `border-ok/50 ${ADD}`,
                )}
              >
                {s}
              </span>
            ))}
            {skillsBefore
              .filter((s) => !skillsAfter.includes(s))
              .map((s) => (
                <span key={s} className={cn("rounded border border-danger/40 px-1.5", DEL)}>
                  {s}
                </span>
              ))}
          </p>
        </>
      )}
      <Heading>Cover letter</Heading>
      <p className="leading-relaxed whitespace-pre-wrap">
        <Words before={before.cover_letter} after={after.cover_letter} />
      </p>
    </div>
  );
}

function Heading({ children }: { children: React.ReactNode }) {
  return <h3 className="mb-2 text-xs font-medium tracking-wide text-fg-muted uppercase">{children}</h3>;
}
