"use client";

import { useMemo } from "react";

import { cn } from "@/components/ui";
import type {
  Highlight,
  MasterCVData,
  TailoredBullet,
  TailoredContent,
  TailoredDraft,
  TailoredSection,
} from "@/lib/types";

import { Highlighted } from "./Highlighted";

export type CvSection = { heading: string; sub?: string; highlights: Map<string, Highlight> };

export function cvIndex(cv: MasterCVData | undefined) {
  const index = { experience: new Map<string, CvSection>(), projects: new Map<string, CvSection>() };
  for (const e of cv?.experience ?? []) {
    index.experience.set(e.id, {
      heading: e.title,
      sub: [e.company, [e.start, e.end ?? "Present"].join(" – ")].join(" · "),
      highlights: new Map((e.highlights ?? []).map((h) => [h.id, h])),
    });
  }
  for (const p of cv?.projects ?? []) {
    index.projects.set(p.id, {
      heading: p.name,
      sub: p.role ?? undefined,
      highlights: new Map((p.highlights ?? []).map((h) => [h.id, h])),
    });
  }
  return index;
}

/** Right pane: the draft, section by section. Each bullet can show the CV highlights it cites. */
export function DraftPane({
  draft,
  content = draft.content,
  cv,
  expanded,
  onToggle,
}: {
  draft: TailoredDraft;
  /** The working copy, when it's ahead of the saved draft. */
  content?: TailoredContent;
  cv: MasterCVData | undefined;
  /** Bullet keys ("experience/<ref_id>/<i>") whose evidence is open. */
  expanded: Set<string>;
  onToggle: (key: string) => void;
}) {
  const index = useMemo(() => cvIndex(cv), [cv]);
  const kw = { matched: draft.matched_keywords };

  const sections = (kind: "experience" | "projects", list: TailoredSection[] | undefined) =>
    (list ?? []).map((section) => {
      const src = index[kind].get(section.ref_id);
      return (
        <section key={section.ref_id} className="mb-4" data-section={`${kind}/${section.ref_id}`}>
          <h4 className="font-medium">
            {src?.heading ?? section.ref_id}
            {src?.sub && <span className="ml-2 font-normal text-fg-muted">{src.sub}</span>}
          </h4>
          {!src && cv && <p className="text-xs text-danger">Not in the CV: {section.ref_id}</p>}
          <ul className="mt-1 grid gap-0.5">
            {section.bullets.map((b, i) => {
              const key = `${kind}/${section.ref_id}/${i}`;
              return (
                <Bullet
                  key={key}
                  bullet={b}
                  keywords={kw}
                  source={src}
                  open={expanded.has(key)}
                  onToggle={() => onToggle(key)}
                />
              );
            })}
          </ul>
        </section>
      );
    });

  return (
    <div className="p-4">
      <Heading>Summary</Heading>
      <p className="mb-4 leading-relaxed">
        <Highlighted text={content.summary} groups={kw} />
      </p>
      <Heading>Experience</Heading>
      {sections("experience", content.experience)}
      {(content.projects?.length ?? 0) > 0 && (
        <>
          <Heading>Projects</Heading>
          {sections("projects", content.projects)}
        </>
      )}
      {(content.skills_to_emphasize?.length ?? 0) > 0 && (
        <>
          <Heading>Skills to emphasise</Heading>
          <p className="mb-4 flex flex-wrap gap-1">
            {content.skills_to_emphasize!.map((s) => (
              <span key={s} className="rounded border border-border px-1.5 text-xs">
                {s}
              </span>
            ))}
          </p>
        </>
      )}
    </div>
  );
}

function Heading({ children }: { children: React.ReactNode }) {
  return <h3 className="mb-2 text-xs font-medium tracking-wide text-fg-muted uppercase">{children}</h3>;
}

function Bullet({
  bullet,
  keywords,
  source,
  open,
  onToggle,
}: {
  bullet: TailoredBullet;
  keywords: Record<string, string[]>;
  source: CvSection | undefined;
  open: boolean;
  onToggle: () => void;
}) {
  const cited = bullet.source_ids.map((id) => ({ id, h: source?.highlights.get(id) }));
  const broken = !!source && cited.some((c) => !c.h);
  return (
    <li data-bullet>
      <button
        type="button"
        aria-expanded={open}
        onClick={onToggle}
        onMouseDown={(e) => e.preventDefault()}
        className="group flex w-full gap-2 rounded px-1 py-0.5 text-left hover:bg-bg-subtle"
      >
        <span aria-hidden className="mt-px w-3 shrink-0 text-fg-muted">
          {open ? "▾" : "▸"}
        </span>
        <span className="flex-1 leading-relaxed">
          <Highlighted text={bullet.text} groups={keywords} />
        </span>
        <span
          className={cn("shrink-0 text-xs", broken ? "text-danger" : "text-fg-muted")}
          title={`Cites ${bullet.source_ids.join(", ") || "nothing"}`}
        >
          {bullet.source_ids.length === 0 ? "no source" : `${bullet.source_ids.length} src`}
        </span>
      </button>
      {open && (
        <div className="mb-1 ml-6 grid gap-1 border-l-2 border-accent/40 pl-3 text-xs" data-evidence>
          {cited.length === 0 && <p className="text-warn">This bullet cites no CV highlight.</p>}
          {cited.map(({ id, h }) =>
            h ? (
              <div key={id}>
                <span className="mr-2 font-mono text-fg-muted">{id}</span>
                <span className="leading-relaxed">{h.text}</span>
                {(h.metrics?.length ?? 0) > 0 && (
                  <span className="ml-2 text-fg-muted">
                    ({h.metrics!.map((m) => `${m.label}: ${m.value}${m.unit ? ` ${m.unit}` : ""}`).join("; ")})
                  </span>
                )}
              </div>
            ) : (
              <p key={id} className="text-danger">
                <span className="mr-2 font-mono">{id}</span>
                {source ? "isn't a highlight of this section in the CV" : "CV loading…"}
              </p>
            ),
          )}
          {(bullet.keywords_used?.length ?? 0) > 0 && (
            <p className="text-fg-muted">keywords used: {bullet.keywords_used!.join(", ")}</p>
          )}
        </div>
      )}
    </li>
  );
}
