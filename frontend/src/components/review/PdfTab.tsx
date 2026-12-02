"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { Button, StatePanel } from "@/components/ui";
import { ApiError, BASE_URL, errorMessage, toApiError, urls } from "@/lib/api";
import type { TailoredDraft } from "@/lib/types";
import { useIsMobile } from "@/lib/useIsMobile";

import { PdfActions } from "./PdfActions";

/**
 * An approved draft shows its PDF. Before that, the HTML preview from the same
 * template (it reloads after each save, so it follows your edits).
 *
 * Both are fetched here rather than pointed at by an iframe `src`, so a failed
 * render shows its reason instead of the API's JSON inside the frame.
 *
 * A phone's browser won't show a PDF inside a page, so there the approved PDF is opened
 * in the browser's own viewer, shared, or downloaded instead.
 */
export function PdfTab({ draft }: { draft: TailoredDraft }) {
  const pdf = draft.pdf;
  const mobile = useIsMobile();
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
            <PdfActions
              className="ml-auto max-sm:ml-0 max-sm:w-full"
              queryKey={["drafts", draft.id, "pdf-blob"]}
              viewUrl={urls.draftPdf(draft.id, true)}
              downloadUrl={urls.draftPdf(draft.id)}
              filename={pdf.filename}
            />
          </>
        ) : (
          <span>Preview of the resume as it will render. Approve to produce the PDF.</span>
        )}
      </p>
      {pdf ? (
        mobile ? (
          <p className="p-4 text-xs text-fg-muted">
            Open the PDF to read it, Share it to send it from your phone (email, WhatsApp, Drive…), or Download it.
          </p>
        ) : (
          <PdfFrame key={pdf.rendered_at} draftId={draft.id} />
        )
      ) : (
        // Reload when the content changes (a save bumps updated_at).
        <ScaledPreview
          queryKey={["drafts", draft.id, "preview", draft.updated_at]}
          load={(signal) => fetchOk(urls.draftPreview(draft.id), signal)}
        />
      )}
    </div>
  );
}

export async function fetchOk(url: string, signal: AbortSignal, init?: RequestInit): Promise<Response> {
  let r: Response;
  try {
    r = await fetch(url, { signal, cache: "no-store", credentials: "include", ...init });
  } catch (e) {
    throw toApiError(e);
  }
  if (!r.ok) {
    const body = await r.json().catch(() => undefined);
    throw new ApiError(r.status, errorMessage(body?.detail, `${r.status} ${r.statusText}`), body?.detail);
  }
  return r;
}

function RenderError({ what, error, onRetry }: { what: string; error: Error; onRetry: () => void }) {
  return (
    <StatePanel
      tone="danger"
      title={`Couldn't render the ${what}.`}
      actions={
        <Button size="sm" onClick={onRetry}>
          Retry
        </Button>
      }
    >
      {error.message}
    </StatePanel>
  );
}

/** The approved PDF, loaded as a blob so a missing or failed file can be explained. */
function PdfFrame({ draftId }: { draftId: string }) {
  const q = useQuery({
    queryKey: ["drafts", draftId, "pdf-blob"],
    queryFn: async ({ signal }) => (await fetchOk(urls.draftPdf(draftId, true), signal)).blob(),
    staleTime: Infinity,
    gcTime: 0,
  });
  const [src, setSrc] = useState<string>();
  useEffect(() => {
    if (!q.data) return;
    const u = URL.createObjectURL(q.data);
    setSrc(u);
    return () => URL.revokeObjectURL(u);
  }, [q.data]);

  if (q.isError) return <RenderError what="PDF" error={q.error} onRetry={() => void q.refetch()} />;
  if (!src) return <StatePanel loading title="Loading PDF…" />;
  return <iframe title="Resume PDF" src={src} className="min-h-0 w-full flex-1 bg-white" />;
}

/** Page width the preview HTML is laid out for (A4 at 96 dpi, plus its margin). */
const PAGE_PX = 840;

/** The HTML preview at page width, scaled down to fit the pane like a PDF viewer would. */
export function ScaledPreview({
  queryKey,
  load,
}: {
  queryKey: readonly unknown[];
  load: (signal: AbortSignal) => Promise<Response>;
}) {
  const q = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const html = await (await load(signal)).text();
      // The preview links its fonts from the API (/assets/…); resolve them there.
      return html.replace(/<head([^>]*)>/i, `<head$1><base href="${BASE_URL}/">`);
    },
    placeholderData: (prev) => prev, // keep the last render on screen while a save re-renders
    staleTime: Infinity,
  });

  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: PAGE_PX, h: 600 });
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    // A hidden pane (collapsed <details>, inactive tab) measures 0: keep the last real size.
    const ro = new ResizeObserver(([e]) => {
      const { width: w, height: h } = e.contentRect;
      if (w > 0 && h > 0) setSize({ w, h });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const scale = Math.max(0.1, Math.min(1, size.w / PAGE_PX));

  return (
    <div ref={box} className="relative min-h-0 flex-1 overflow-hidden bg-white">
      {q.isError ? (
        <div className="absolute inset-0 bg-bg">
          <RenderError what="preview" error={q.error} onRetry={() => void q.refetch()} />
        </div>
      ) : q.data === undefined ? (
        <div className="absolute inset-0 bg-bg">
          <StatePanel loading title="Rendering preview…" />
        </div>
      ) : (
        <iframe
          title="Resume preview"
          srcDoc={q.data}
          sandbox="allow-same-origin"
          style={{ width: PAGE_PX, height: size.h / scale, transform: `scale(${scale})`, transformOrigin: "0 0" }}
          className="block border-0"
        />
      )}
    </div>
  );
}
