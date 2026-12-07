"use client";

import { useState } from "react";

import { Button, Dialog, Kbd } from "@/components/ui";
import type { DraftLanguage } from "@/lib/queries";

/** Ask for an optional instruction, then start a new revision. */
export function RegenerateDialog({
  open,
  nextRevision,
  language: current,
  pending,
  onClose,
  onSubmit,
}: {
  open: boolean;
  nextRevision: number;
  /** The current draft's language, the default for the new one. */
  language: DraftLanguage;
  pending: boolean;
  onClose: () => void;
  onSubmit: (instructions: string, language: DraftLanguage) => void;
}) {
  const [text, setText] = useState("");
  const [language, setLanguage] = useState<DraftLanguage>(current);
  return (
    <Dialog open={open} onClose={onClose} title={`Regenerate as r${nextRevision}`}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit(text.trim(), language);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            e.currentTarget.requestSubmit();
          }
        }}
        className="grid gap-3"
      >
        <label className="grid gap-1 text-xs text-fg-muted">
          Instruction for the model (optional)
          <textarea
            data-autofocus
            value={text}
            onChange={(e) => setText(e.target.value)}
            rows={3}
            placeholder="e.g. lean harder on Kafka; keep the summary to two lines"
            className="resize-none rounded border border-border bg-bg p-2 text-sm text-fg focus:border-accent focus:outline-none"
          />
        </label>
        <label className="flex items-center gap-2 text-xs text-fg-muted">
          Language
          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value as DraftLanguage)}
            className="h-7 rounded border border-border bg-bg px-2 text-xs text-fg focus:border-accent focus:outline-none"
          >
            <option value="en">English</option>
            <option value="fr">French</option>
          </select>
          <span>Resume, headings and cover letter. Names of tools, employers and titles stay as in your CV.</span>
        </label>
        <p className="text-xs text-fg-muted">
          The current revision stays in the revision list, with your edits; the new one replaces it as the draft.
        </p>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={pending}>
            {pending ? "Starting…" : "Regenerate"} <Kbd keys="mod+enter" inverse />
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
