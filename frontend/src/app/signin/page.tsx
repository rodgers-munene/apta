import { Suspense } from "react";

import { SignInView } from "@/components/SignInView";

// The error comes from the URL (useSearchParams), which needs a Suspense boundary.
export default function SignInPage() {
  return (
    <Suspense>
      <SignInView />
    </Suspense>
  );
}
