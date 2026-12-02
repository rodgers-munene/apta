"use client";

import { useQuery } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";

import { Button, cn, useToast } from "@/components/ui";

import { fetchOk } from "./PdfTab";

const noop = () => () => {};
const pdfProbe = () => new File([""], "probe.pdf", { type: "application/pdf" });
/** Whether this browser can hand a file to the phone's share sheet (WhatsApp, email, Drive…). */
const useCanShareFiles = () =>
  useSyncExternalStore(
    noop,
    () => typeof navigator.share === "function" && !!navigator.canShare?.({ files: [pdfProbe()] }),
    () => false,
  );

/**
 * Open, share or download a PDF. Opening uses the browser's own PDF viewer, which works on a
 * phone where a PDF inside the page doesn't. Sharing needs the file in hand before the tap
 * (a share must start straight from the tap), so it is fetched as soon as sharing is possible.
 */
export function PdfActions({
  queryKey,
  viewUrl,
  downloadUrl,
  filename,
  className,
}: {
  queryKey: readonly unknown[];
  viewUrl: string;
  downloadUrl: string;
  filename: string;
  className?: string;
}) {
  const toast = useToast();
  const canShare = useCanShareFiles();
  const blob = useQuery({
    queryKey,
    queryFn: async ({ signal }) => (await fetchOk(viewUrl, signal)).blob(),
    enabled: canShare,
    staleTime: Infinity,
    gcTime: 0,
  });

  const share = () => {
    if (!blob.data) return;
    const file = new File([blob.data], filename, { type: "application/pdf" });
    navigator.share({ files: [file], title: filename }).catch((e: unknown) => {
      // Closing the share sheet is not an error.
      if (!(e instanceof DOMException && e.name === "AbortError"))
        toast(`Couldn't share the PDF: ${String(e)}`, "error");
    });
  };

  const link = "touch inline-flex items-center rounded-md border border-border bg-bg-subtle px-2 text-xs font-medium";
  return (
    <span className={cn("flex flex-wrap items-center gap-2", className)} data-testid="pdf-actions">
      <a href={viewUrl} target="_blank" rel="noreferrer" className={cn(link, "h-6")}>
        Open PDF
      </a>
      {canShare && (
        <Button size="sm" onClick={share} disabled={!blob.data} title={blob.isError ? blob.error.message : undefined}>
          {blob.isError ? "Can't share" : blob.data ? "Share" : "Preparing…"}
        </Button>
      )}
      <a href={downloadUrl} download={filename} className={cn(link, "h-6")} data-testid="pdf-download">
        Download
      </a>
    </span>
  );
}
