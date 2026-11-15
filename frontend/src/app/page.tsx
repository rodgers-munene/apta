import { Suspense } from "react";

import { QueueView } from "@/components/queue/QueueView";

// The queue reads its filters from the URL (useSearchParams), which needs a
// Suspense boundary for static rendering.
export default function QueuePage() {
  return (
    <Suspense>
      <QueueView />
    </Suspense>
  );
}
