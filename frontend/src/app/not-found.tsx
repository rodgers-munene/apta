import Link from "next/link";

import { StatePanel } from "@/components/ui";

export default function NotFound() {
  return (
    <StatePanel
      title="Page not found."
      actions={
        <Link href="/" className="text-accent hover:underline">
          Go to the queue
        </Link>
      }
    />
  );
}
