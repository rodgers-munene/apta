"use client";

// The editable working copy of a draft's content, saved with a debounce through
// PATCH /drafts/{id}/content (which takes the whole object).
//
// Edits show at once from the working copy; saves run one at a time, and a save
// that finishes while newer edits are waiting is followed by another. Call
// `flush()` before anything that reads the saved content on the server
// (approve, preview, cover-letter download) or leaves the page.

import { useCallback, useEffect, useRef, useState } from "react";

import { useSaveDraftContent } from "@/lib/queries";
import type { TailoredBullet, TailoredContent, TailoredDraft, TailoredSection } from "@/lib/types";

export const SAVE_DEBOUNCE_MS = 800;

/** Bullets get a client-side key so they keep their identity (focus, React keys) when reordered. */
export type EditBullet = TailoredBullet & { key: string };
export type EditSection = Omit<TailoredSection, "bullets"> & { bullets: EditBullet[] };
export type EditContent = Omit<TailoredContent, "experience" | "projects"> & {
  experience: EditSection[];
  projects: EditSection[];
};
export type SectionKind = "experience" | "projects";

export type SaveState = { kind: "saved" } | { kind: "dirty" } | { kind: "saving" } | { kind: "error"; message: string };

let nextKey = 0;
export const newBulletKey = () => `b${++nextKey}`;

export function toEditable(c: TailoredContent): EditContent {
  const sections = (list: TailoredSection[] | undefined) =>
    (list ?? []).map((s) => ({ ...s, bullets: s.bullets.map((b) => ({ ...b, key: newBulletKey() })) }));
  return { ...c, experience: sections(c.experience), projects: sections(c.projects) };
}

export function fromEditable(e: EditContent): TailoredContent {
  const sections = (list: EditSection[]) =>
    list.map((s) => ({
      ref_id: s.ref_id,
      bullets: s.bullets.map((b) => ({ text: b.text, source_ids: b.source_ids, keywords_used: b.keywords_used ?? [] })),
    }));
  return {
    summary: e.summary,
    experience: sections(e.experience),
    projects: sections(e.projects),
    skills_to_emphasize: e.skills_to_emphasize ?? [],
    added_keywords: e.added_keywords ?? [],
    matched_keywords: e.matched_keywords,
    missing_keywords: e.missing_keywords,
    match_score: e.match_score,
    cover_letter: e.cover_letter,
  };
}

export function useDraftEditor(draft: TailoredDraft | undefined) {
  const save = useSaveDraftContent();
  const [content, setContent] = useState<EditContent | null>(null);
  const [state, setState] = useState<SaveState>({ kind: "saved" });

  const draftId = useRef<string | null>(null);
  const latest = useRef<EditContent | null>(null);
  const savedJson = useRef("");
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const inflight = useRef<Promise<void> | null>(null);

  // Load the draft's content when a different draft is shown. A refetch of the
  // same draft (e.g. the response to our own save) doesn't reset the working copy.
  useEffect(() => {
    if (!draft || draft.id === draftId.current) return;
    clearTimeout(timer.current);
    draftId.current = draft.id;
    const e = toEditable(draft.content);
    latest.current = e;
    savedJson.current = JSON.stringify(fromEditable(e));
    setContent(e);
    setState({ kind: "saved" });
  }, [draft]);

  const isDirty = () => !!latest.current && JSON.stringify(fromEditable(latest.current)) !== savedJson.current;

  /** Save now. Resolves true once the server has everything, false if a save failed. */
  const flush = useCallback(async (): Promise<boolean> => {
    clearTimeout(timer.current);
    for (;;) {
      if (inflight.current) {
        await inflight.current;
        continue;
      }
      const id = draftId.current;
      if (!id || !latest.current) return true;
      const body = fromEditable(latest.current);
      const json = JSON.stringify(body);
      if (json === savedJson.current) {
        setState({ kind: "saved" });
        return true;
      }
      let ok = true;
      setState({ kind: "saving" });
      inflight.current = save
        .mutateAsync({ id, content: body })
        .then(
          () => {
            if (draftId.current === id) savedJson.current = json;
          },
          (err: Error) => {
            ok = false;
            setState({ kind: "error", message: err.message });
          },
        )
        .finally(() => {
          inflight.current = null;
        });
      await inflight.current;
      if (!ok) return false;
    }
  }, [save]);

  const update = useCallback(
    (fn: (c: EditContent) => EditContent) => {
      if (!latest.current) return;
      const next = fn(latest.current);
      latest.current = next;
      setContent(next);
      setState({ kind: "dirty" });
      clearTimeout(timer.current);
      timer.current = setTimeout(() => void flush(), SAVE_DEBOUNCE_MS);
    },
    [flush],
  );

  // Warn before closing the tab with unsaved edits.
  useEffect(() => {
    const onUnload = (e: BeforeUnloadEvent) => {
      if (isDirty() || inflight.current) e.preventDefault();
    };
    window.addEventListener("beforeunload", onUnload);
    return () => window.removeEventListener("beforeunload", onUnload);
  }, []);

  useEffect(() => () => clearTimeout(timer.current), []);

  return { content, update, flush, state };
}

export type DraftEditorApi = ReturnType<typeof useDraftEditor>;
