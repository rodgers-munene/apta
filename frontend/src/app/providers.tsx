"use client";

import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { ToastProvider, useToast } from "@/components/ui";
import { ApiError, isSignedOut } from "@/lib/api";
import { HotkeysProvider } from "@/lib/hotkeys";

export function Providers({ children }: { children: ReactNode }) {
  return (
    <ToastProvider>
      <QueryProvider>
        <HotkeysProvider>{children}</HotkeysProvider>
      </QueryProvider>
    </ToastProvider>
  );
}

/** Pages anyone can read: signing in, and the manual, which explains how to get in. */
const PUBLIC = ["/signin", "/help"];

/** Signed out (no session, or it expired): a full load of /signin, which also drops the cache. */
function toSignIn() {
  if (!PUBLIC.includes(window.location.pathname)) window.location.assign("/signin");
}

function QueryProvider({ children }: { children: ReactNode }) {
  const toast = useToast();
  // One client per browser tab; errors from any query or mutation surface as a toast.
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 5_000,
            // A 4xx (not found, bad id) won't change on retry; a 5xx or an unreachable API might.
            retry: (count, err) => count < 1 && !(err instanceof ApiError && err.status >= 400 && err.status < 500),
            refetchOnWindowFocus: true,
          },
        },
        queryCache: new QueryCache({
          // Background refetch failures only: the first load shows its error in place.
          onError: (err, query) => {
            if (isSignedOut(err)) return toSignIn();
            if (query.state.data !== undefined) toast(`Refresh failed: ${err.message}`, "error");
          },
        }),
        // Mutations that show their own error (meta: { inlineError: true }) don't toast.
        mutationCache: new MutationCache({
          onError: (err, _vars, _ctx, mutation) => {
            if (isSignedOut(err)) return toSignIn();
            if (!mutation.meta?.inlineError) toast(err.message, "error");
          },
        }),
      }),
  );
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
