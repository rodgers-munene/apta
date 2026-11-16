"use client";

import { useEffect } from "react";

import { Button, StatePanel } from "@/components/ui";

// A render error anywhere below the layout lands here instead of a blank page.
export default function RouteError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => console.error(error), [error]);
  return (
    <StatePanel
      tone="danger"
      title="Something broke on this screen."
      actions={
        <>
          <Button size="sm" onClick={reset}>
            Try again
          </Button>
          <Button size="sm" onClick={() => window.location.assign("/")}>
            Go to the queue
          </Button>
        </>
      }
    >
      {error.message}
    </StatePanel>
  );
}
