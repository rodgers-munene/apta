"use client";

// Edit mode of the Bullets tab: the summary, every bullet and the emphasised
// skills as text fields. Changes go to the working copy (useDraftEditor), which
// autosaves.
//
// In a bullet: Enter splits it into a new bullet, Backspace in an empty one
// removes it, Alt+↑/↓ moves it.
//
// The model picks only the roles and projects that fit the posting; any other
// one in the master CV can be added back (its highlights become cited bullets)
// and any can be removed.

import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";

import { Kbd } from "@/components/ui";
import type { AddedKeyword, Highlight, MasterCVData } from "@/lib/types";

import { cvIndex, type CvSection } from "./DraftPane";
import { newBulletKey, type EditBullet, type EditContent, type EditSection, type SectionKind } from "./useDraftEditor";

type Focus = { key: string; caret: "start" | "end" } | null;

const fieldClass =
  "w-full resize-none rounded border border-border bg-bg px-2 py-1 leading-relaxed field-sizing-content " +
  "focus:border-accent focus:outline-none";

export function DraftEditor({
  content,
  cv,
  onChange,
}: {
  content: EditContent;
  cv: MasterCVData | undefined;
  onChange: (fn: (c: EditContent) => EditContent) => void;
}) {
  const index = useMemo(() => cvIndex(cv), [cv]);
  const [focus, setFocus] = useState<Focus>(null);

  const editSection = (kind: SectionKind, ref: string, fn: (bullets: EditBullet[]) => EditBullet[]) =>
    onChange((c) => ({
      ...c,
      [kind]: c[kind].map((s) => (s.ref_id === ref ? { ...s, bullets: fn(s.bullets) } : s)),
    }));

  /** Add a CV role or project, in the CV's order, with one cited bullet per highlight. */
  const addSection = (kind: SectionKind, ref: string) => {
    const src = index[kind].get(ref);
    if (!src) return;
    const order = [...index[kind].keys()];
    const bullets = [...src.highlights.values()].map((h) => ({
      key: newBulletKey(),
      text: h.text,
      source_ids: [h.id],
      keywords_used: [],
    }));
    onChange((c) => ({
      ...c,
      [kind]: [...c[kind], { ref_id: ref, bullets }].sort(
        (a, b) => order.indexOf(a.ref_id) - order.indexOf(b.ref_id),
      ),
    }));
    if (bullets[0]) setFocus({ key: bullets[0].key, caret: "end" });
  };
  const removeSection = (kind: SectionKind, ref: string) =>
    onChange((c) => ({ ...c, [kind]: c[kind].filter((s) => s.ref_id !== ref) }));

  const sections = (kind: SectionKind, list: EditSection[]) =>
    list.map((section) => {
      const src = index[kind].get(section.ref_id);
      const edit = (fn: (b: EditBullet[]) => EditBullet[]) => editSection(kind, section.ref_id, fn);
      const add = (at: number, text = "") => {
        const key = newBulletKey();
        edit((bs) => [...bs.slice(0, at), { key, text, source_ids: [], keywords_used: [] }, ...bs.slice(at)]);
        setFocus({ key, caret: "start" });
      };
      return (
        <section key={section.ref_id} className="mb-4" data-section={`${kind}/${section.ref_id}`}>
          <h4 className="mb-1 flex items-baseline gap-2 font-medium">
            <span className="min-w-0 flex-1">
              {src?.heading ?? section.ref_id}
              {src?.sub && <span className="ml-2 font-normal text-fg-muted">{src.sub}</span>}
            </span>
            <button
              type="button"
              onClick={() => removeSection(kind, section.ref_id)}
              className="shrink-0 text-xs font-normal text-fg-muted hover:text-danger"
              title={`Leave this ${kind === "experience" ? "role" : "project"} out of the resume`}
            >
              Remove {kind === "experience" ? "role" : "project"}
            </button>
          </h4>
          <ul className="grid gap-1.5">
            {section.bullets.map((b, i) => (
              <BulletField
                key={b.key}
                bullet={b}
                source={src}
                focus={focus?.key === b.key ? focus.caret : null}
                onFocused={() => setFocus(null)}
                isFirst={i === 0}
                isLast={i === section.bullets.length - 1}
                onText={(text) => edit((bs) => bs.map((x) => (x.key === b.key ? { ...x, text } : x)))}
                onSources={(source_ids) => edit((bs) => bs.map((x) => (x.key === b.key ? { ...x, source_ids } : x)))}
                onSplit={(before, after) => {
                  edit((bs) => bs.map((x) => (x.key === b.key ? { ...x, text: before } : x)));
                  add(i + 1, after);
                }}
                onRemove={(refocus) => {
                  const prev = section.bullets[i - 1] ?? section.bullets[i + 1];
                  edit((bs) => bs.filter((x) => x.key !== b.key));
                  if (refocus && prev) setFocus({ key: prev.key, caret: "end" });
                }}
                onMove={(delta) => {
                  const j = i + delta;
                  if (j < 0 || j >= section.bullets.length) return;
                  edit((bs) => {
                    const n = [...bs];
                    [n[i], n[j]] = [n[j], n[i]];
                    return n;
                  });
                  setFocus({ key: b.key, caret: "end" });
                }}
              />
            ))}
          </ul>
          <button
            type="button"
            onClick={() => add(section.bullets.length)}
            className="mt-1 ml-6 text-xs text-fg-muted hover:text-fg"
          >
            + Add bullet
          </button>
        </section>
      );
    });

  return (
    <div className="p-4" data-editor>
      <p className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-fg-muted">
        <span>
          <Kbd keys="enter" /> split bullet
        </span>
        <span>
          <Kbd keys="backspace" /> on empty: remove
        </span>
        <span>
          <Kbd keys="alt+arrowup" />
          <Kbd keys="alt+arrowdown" /> move
        </span>
        <span>
          <Kbd keys="escape" /> done
        </span>
      </p>
      <Heading>Summary</Heading>
      <textarea
        aria-label="Summary"
        value={content.summary}
        onChange={(e) => onChange((c) => ({ ...c, summary: e.target.value }))}
        className={`${fieldClass} mb-4 min-h-16`}
      />
      <Heading>Experience</Heading>
      {sections("experience", content.experience)}
      <AddSection kind="experience" index={index} used={content.experience} onAdd={addSection} />
      {(content.projects.length > 0 || index.projects.size > 0) && (
        <>
          <Heading>Projects</Heading>
          {sections("projects", content.projects)}
          <AddSection kind="projects" index={index} used={content.projects} onAdd={addSection} />
        </>
      )}
      <Heading>Skills to emphasise</Heading>
      <SkillsField
        skills={content.skills_to_emphasize ?? []}
        onChange={(skills_to_emphasize) => onChange((c) => ({ ...c, skills_to_emphasize }))}
      />
      {(content.added_keywords ?? []).length > 0 && (
        <>
          <Heading>Added keywords</Heading>
          <AddedKeywordsField
            added={content.added_keywords ?? []}
            onRemove={(kw) =>
              onChange((c) => {
                const k = kw.toLowerCase();
                return {
                  ...c,
                  added_keywords: (c.added_keywords ?? []).filter((a) => a.keyword.toLowerCase() !== k),
                  skills_to_emphasize: (c.skills_to_emphasize ?? []).filter((x) => x.toLowerCase() !== k),
                  matched_keywords: c.matched_keywords.filter((x) => x.toLowerCase() !== k),
                };
              })
            }
          />
        </>
      )}
    </div>
  );
}

/** "+ Add role from your CV": the CV's roles (or projects) the draft leaves out. */
function AddSection({
  kind,
  index,
  used,
  onAdd,
}: {
  kind: SectionKind;
  index: ReturnType<typeof cvIndex>;
  used: EditSection[];
  onAdd: (kind: SectionKind, ref: string) => void;
}) {
  const taken = new Set(used.map((s) => s.ref_id));
  const left = [...index[kind].entries()].filter(([id]) => !taken.has(id));
  if (left.length === 0) return null;
  const noun = kind === "experience" ? "role" : "project";
  return (
    <select
      aria-label={`Add a ${noun} from your CV`}
      value=""
      onChange={(e) => e.target.value && onAdd(kind, e.target.value)}
      className="mb-4 h-6 max-w-full rounded border border-dashed border-border bg-bg px-1 text-xs text-fg-muted"
      data-testid={`add-${noun}`}
    >
      <option value="">+ Add {noun} from your CV ({left.length} left out)</option>
      {left.map(([id, s]) => (
        <option key={id} value={id}>
          {s.heading}
          {s.sub ? ` · ${s.sub}` : ""}
        </option>
      ))}
    </select>
  );
}

/** Terms the model added because the CV's highlights show them. Removing one also drops it from skills and matched. */
function AddedKeywordsField({ added, onRemove }: { added: AddedKeyword[]; onRemove: (keyword: string) => void }) {
  return (
    <div className="mb-4 flex flex-wrap gap-1 text-xs">
      {added.map((a) => (
        <span
          key={a.keyword}
          title={`${a.reason} (cites ${a.source_ids.join(", ")})`}
          className="inline-flex items-center gap-1 rounded border border-accent/40 px-1.5 text-fg"
        >
          {a.keyword}
          <button
            type="button"
            aria-label={`Remove added keyword ${a.keyword}`}
            onClick={() => onRemove(a.keyword)}
            className="text-fg-muted hover:text-danger"
          >
            ✕
          </button>
        </span>
      ))}
    </div>
  );
}

function Heading({ children }: { children: React.ReactNode }) {
  return <h3 className="mb-2 text-xs font-medium tracking-wide text-fg-muted uppercase">{children}</h3>;
}

function BulletField({
  bullet,
  source,
  focus,
  onFocused,
  isFirst,
  isLast,
  onText,
  onSources,
  onSplit,
  onRemove,
  onMove,
}: {
  bullet: EditBullet;
  source: CvSection | undefined;
  focus: "start" | "end" | null;
  onFocused: () => void;
  isFirst: boolean;
  isLast: boolean;
  onText: (text: string) => void;
  onSources: (ids: string[]) => void;
  onSplit: (before: string, after: string) => void;
  onRemove: (refocus: boolean) => void;
  onMove: (delta: number) => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!focus || !el) return;
    el.focus();
    const at = focus === "start" ? 0 : el.value.length;
    el.setSelectionRange(at, at);
    onFocused();
  }, [focus, onFocused]);

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    const el = e.currentTarget;
    const plain = !e.metaKey && !e.ctrlKey && !e.altKey && !e.shiftKey;
    if (e.key === "Enter" && plain) {
      e.preventDefault();
      onSplit(el.value.slice(0, el.selectionStart).trimEnd(), el.value.slice(el.selectionEnd).trimStart());
    } else if (e.key === "Backspace" && plain && el.value === "") {
      e.preventDefault();
      onRemove(true);
    } else if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      e.preventDefault();
      onMove(e.key === "ArrowUp" ? -1 : 1);
    }
  };

  const available: Highlight[] = [...(source?.highlights.values() ?? [])].filter(
    (h) => !bullet.source_ids.includes(h.id),
  );

  return (
    <li className="flex gap-1.5" data-bullet>
      <span className="flex w-4 shrink-0 flex-col items-center pt-1 text-xs text-fg-muted">
        <button
          type="button"
          tabIndex={-1}
          disabled={isFirst}
          onClick={() => onMove(-1)}
          aria-label="Move up"
          className="hover:text-fg disabled:opacity-30"
        >
          ▲
        </button>
        <button
          type="button"
          tabIndex={-1}
          disabled={isLast}
          onClick={() => onMove(1)}
          aria-label="Move down"
          className="hover:text-fg disabled:opacity-30"
        >
          ▼
        </button>
      </span>
      <div className="min-w-0 flex-1">
        <textarea
          ref={ref}
          aria-label="Bullet"
          rows={1}
          value={bullet.text}
          // A bullet is one line in the resume.
          onChange={(e) => onText(e.target.value.replace(/\s*\n\s*/g, " "))}
          onKeyDown={onKeyDown}
          className={fieldClass}
        />
        <div className="mt-0.5 flex flex-wrap items-center gap-1 text-xs">
          {bullet.source_ids.length === 0 && <span className="text-warn">cites nothing</span>}
          {bullet.source_ids.map((id) => {
            const h = source?.highlights.get(id);
            return (
              <span
                key={id}
                title={h?.text ?? "Not a highlight of this section in the CV"}
                className={`inline-flex items-center gap-1 rounded border px-1 font-mono ${h ? "border-border text-fg-muted" : "border-danger/50 text-danger"}`}
              >
                {id}
                <button
                  type="button"
                  tabIndex={-1}
                  aria-label={`Stop citing ${id}`}
                  onClick={() => onSources(bullet.source_ids.filter((x) => x !== id))}
                  className="hover:text-fg"
                >
                  ✕
                </button>
              </span>
            );
          })}
          {available.length > 0 && (
            <select
              aria-label="Cite a CV highlight"
              tabIndex={-1}
              value=""
              onChange={(e) => e.target.value && onSources([...bullet.source_ids, e.target.value])}
              className="h-5 max-w-56 rounded border border-border bg-bg px-1 text-fg-muted"
            >
              <option value="">+ cite…</option>
              {available.map((h) => (
                <option key={h.id} value={h.id}>
                  {h.id}: {h.text.length > 70 ? `${h.text.slice(0, 70)}…` : h.text}
                </option>
              ))}
            </select>
          )}
        </div>
      </div>
      <button
        type="button"
        tabIndex={-1}
        onClick={() => onRemove(false)}
        aria-label="Remove bullet"
        title="Remove bullet"
        className="h-6 shrink-0 px-1 text-xs text-fg-muted hover:text-danger"
      >
        ✕
      </button>
    </li>
  );
}

/** Comma-separated; parsed when the field loses focus so typing ", " isn't eaten. */
function SkillsField({ skills, onChange }: { skills: string[]; onChange: (s: string[]) => void }) {
  const joined = skills.join(", ");
  const [text, setText] = useState(joined);
  useEffect(() => setText(joined), [joined]);
  const commit = () => {
    const next = text
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (next.join(", ") !== joined) onChange(next);
    else setText(joined);
  };
  return (
    <input
      aria-label="Skills to emphasise (comma-separated)"
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
      className={`${fieldClass} mb-4`}
    />
  );
}
