"use client";

import { useEffect } from "react";

import "./globals.css";

// Errors outside app/error.tsx land here: the root layout (header, status, user menu)
// and script files that fail to load. The common case is a tab left open across a
// deploy: its page asks for the old build's files, which are gone, so one reload
// fixes it. Anything else shows its message instead of a blank page.

const RELOADED = "apta:reloaded-after-error";

function isStaleBuild(error: Error): boolean {
  return /ChunkLoadError|Loading (CSS )?chunk|Failed to fetch dynamically imported module|Failed to load chunk/i.test(
    `${error.name} ${error.message}`,
  );
}

export default function GlobalError({ error }: { error: Error & { digest?: string } }) {
  const stale = isStaleBuild(error);

  useEffect(() => {
    console.error(error);
    if (!stale) return;
    // Reload once; if the error survives a reload it isn't a stale build, so show it.
    const last = Number(sessionStorage.getItem(RELOADED) ?? 0);
    if (Date.now() - last > 30_000) {
      sessionStorage.setItem(RELOADED, String(Date.now()));
      window.location.reload();
    }
  }, [error, stale]);

  return (
    <html lang="en">
      <body className="flex h-dvh items-center justify-center p-6 font-sans antialiased">
        <div className="grid max-w-md gap-3 text-sm">
          <h1 className="text-base font-semibold">
            {stale ? "Apta was updated. Reloading…" : "Something broke while loading Apta."}
          </h1>
          {!stale && <p className="break-words text-fg-muted">{error.message || "Unknown error"}</p>}
          {error.digest && <p className="text-xs text-fg-muted">Reference: {error.digest}</p>}
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="rounded border border-border px-3 py-1 hover:border-accent"
            >
              Reload
            </button>
            <button
              type="button"
              onClick={() => window.location.assign("/")}
              className="rounded border border-border px-3 py-1 hover:border-accent"
            >
              Go to the queue
            </button>
          </div>
        </div>
      </body>
    </html>
  );
}
