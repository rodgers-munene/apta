import { Suspense } from "react";

import { ReviewView } from "@/components/review/ReviewView";

// Split-screen review: the posting on the left, the tailored draft and its
// evidence on the right. Editing and approving come on Day 14.
export default async function ReviewPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <Suspense>
      <ReviewView key={id} jobId={id} />
    </Suspense>
  );
}
