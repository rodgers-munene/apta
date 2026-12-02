"use client";

import { usePathname } from "next/navigation";

import { Button } from "@/components/ui";
import { useMe, useSignOut } from "@/lib/queries";

/** Who is signed in, and a way out. Hidden on /signin. */
export function UserMenu() {
  const onSignIn = usePathname() === "/signin";
  const me = useMe({ enabled: !onSignIn });
  const signOut = useSignOut();
  if (onSignIn || !me.data) return null;
  return (
    <div className="flex items-center gap-2 text-xs text-fg-muted max-sm:ml-auto">
      <span title={me.data.email} data-testid="signed-in-as" className="max-w-40 truncate">
        {me.data.name ?? me.data.email}
      </span>
      <Button
        size="sm"
        variant="ghost"
        disabled={signOut.isPending}
        onClick={() => signOut.mutate(undefined, { onSettled: () => window.location.assign("/signin") })}
      >
        Sign out
      </Button>
    </div>
  );
}
