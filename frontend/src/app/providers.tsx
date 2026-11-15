"use client";

import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { ToastProvider, useToast } from "@/components/ui";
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

function QueryProvider({ children }: { children: ReactNode }) {
  const toast = useToast();
  // One client per browser tab; errors from any query or mutation surface as a toast.
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { staleTime: 5_000, retry: 1, refetchOnWindowFocus: true },
        },
        queryCache: new QueryCache({
          // Background refetch failures only: the first load shows its error in place.
          onError: (err, query) => query.state.data !== undefined && toast(`Refresh failed: ${err.message}`, "error"),
        }),
        // Mutations that show their own error (meta: { inlineError: true }) don't toast.
        mutationCache: new MutationCache({
          onError: (err, _vars, _ctx, mutation) => !mutation.meta?.inlineError && toast(err.message, "error"),
        }),
      }),
  );
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
