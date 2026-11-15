"use client";

import { useEffect, useRef, useState } from "react";

import { urls } from "@/lib/api";
import type { TailoredDraft } from "@/lib/types";

/**
 * An approved draft shows its PDF. Before that, the HTML preview from the same
 * template (it reloads after each save, so it follows your edits).
 */
export function PdfTab({ draft }: { draft: TailoredDraft }) {
  const pdf = draft.pdf;
  return (
    <div className="flex h-full flex-col">
      <p className="flex flex-wrap items-center gap-x-3 border-b border-border px-4 py-1.5 text-xs text-fg-muted">
        {pdf ? (
          <>
            <span className="text-ok">Approved PDF</span>
            <span>
              {pdf.pages} {pdf.pages === 1 ? "page" : "pages"} · {pdf.page_size} · {pdf.density}
            </span>
            <span className="font-mono">{pdf.filename}</span>
            {pdf.warnings.map((w) => (
              <span key={w} className="text-warn">
                {w}
              </span>
            ))}
          </>
        ) : (
          <span>Preview of the resume as it will render. Approve to produce the PDF.</span>
        )}
      </p>
      {pdf ? (
        <iframe
          key={pdf.rendered_at}
          title="Resume PDF"
          src={urls.draftPdf(draft.id, true)}
          className="min-h-0 w-full flex-1 bg-white"
        />
      ) : (
        // Reload when the content changes (a save bumps updated_at).
        <ScaledPreview key={draft.updated_at} src={urls.draftPreview(draft.id)} />
      )}
    </div>
  );
}

/** Page width the preview HTML is laid out for (A4 at 96 dpi, plus its margin). */
const PAGE_PX = 840;

/** The HTML preview at page width, scaled down to fit the pane like a PDF viewer would. */
function ScaledPreview({ src }: { src: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: PAGE_PX, h: 600 });
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setSize({ w: e.contentRect.width, h: e.contentRect.height }));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const scale = Math.min(1, size.w / PAGE_PX);
  return (
    <div ref={box} className="min-h-0 flex-1 overflow-hidden bg-white">
      <iframe
        title="Resume preview"
        src={src}
        style={{ width: PAGE_PX, height: size.h / scale, transform: `scale(${scale})`, transformOrigin: "0 0" }}
        className="block border-0"
      />
    </div>
  );
}
