"use client";

import { useState } from "react";

import { Button, Dialog, Kbd } from "@/components/ui";

/** Ask for an optional instruction, then start a new revision. */
export function RegenerateDialog({
  open,
  nextRevision,
  pending,
  onClose,
  onSubmit,
}: {
  open: boolean;
  nextRevision: number;
  pending: boolean;
  onClose: () => void;
  onSubmit: (instructions: string) => void;
}) {
  const [text, setText] = useState("");
  return (
    <Dialog open={open} onClose={onClose} title={`Regenerate as r${nextRevision}`}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit(text.trim());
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
