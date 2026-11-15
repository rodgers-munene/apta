"use client";

import { forwardRef } from "react";

const words = (s: string) => (s.trim() ? s.trim().split(/\s+/).length : 0);

/** The cover letter, editable while the draft is; saved with the rest of the content. */
export const CoverLetterTab = forwardRef<
  HTMLTextAreaElement,
  { text: string; editable: boolean; onChange: (text: string) => void; onDownload: () => void }
>(function CoverLetterTab({ text, editable, onChange, onDownload }, ref) {
  return (
    <div className="flex h-full flex-col p-4">
      <div className="mb-2 flex items-center gap-3 text-xs text-fg-muted">
        <span className="tabular-nums">{words(text)} words</span>
        {!editable && <span>read-only (this revision is no longer a draft)</span>}
        <button type="button" onClick={onDownload} className="ml-auto hover:text-fg">
          Download .txt
        </button>
      </div>
      <textarea
        ref={ref}
        aria-label="Cover letter"
        value={text}
        readOnly={!editable}
        onChange={(e) => onChange(e.target.value)}
        className="min-h-0 w-full flex-1 resize-none rounded border border-border bg-bg p-3 leading-relaxed focus:border-accent focus:outline-none read-only:text-fg-muted"
      />
    </div>
  );
});
