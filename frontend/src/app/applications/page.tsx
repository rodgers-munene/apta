import { Suspense } from "react";

import { ApplicationsView } from "@/components/applications/ApplicationsView";

// Filters come from the URL (useSearchParams), which needs a Suspense boundary.
export default function ApplicationsPage() {
  return (
    <Suspense>
      <ApplicationsView />
    </Suspense>
  );
}
