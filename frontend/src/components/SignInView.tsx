"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { StatePanel } from "@/components/ui";
import { urls } from "@/lib/api";

// Why /auth/google/callback sent the browser back here (?error=...).
const ERRORS: Record<string, string> = {
  not_invited: "That Google account isn't invited to Apta. Ask the admin to invite it, then try again.",
  failed: "Google didn't complete the sign-in. Try again.",
  expired: "The sign-in took too long, or was started in another tab. Try again.",
  cancelled: "Sign-in was cancelled.",
  too_many: "Too many sign-in attempts from this network. Wait 10 minutes, then try again.",
  not_configured: "Sign-in isn't set up: GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are missing from the API's .env.",
};

export function SignInView() {
  const error = useSearchParams().get("error");
  const message = error ? (ERRORS[error] ?? "Sign-in failed. Try again.") : null;
  return (
    <div className="grid h-full place-items-center">
      <div className="grid w-80 max-w-[calc(100vw-2rem)] gap-3 rounded border border-border p-6">
        <h1 className="text-base font-semibold">Sign in to Apta</h1>
        <p className="text-xs text-fg-muted">Apta is invite-only. Use the Google account you were invited with.</p>
        {message && <StatePanel tone="danger" title={message} className="p-0" />}
        {/* A full navigation, not fetch: the API redirects the browser to Google and back. */}
        <a
          href={urls.signIn}
          data-testid="google-sign-in"
          className="touch flex h-8 items-center justify-center rounded border border-accent bg-accent font-medium text-white hover:opacity-90"
        >
          Sign in with Google
        </a>
        <div className="flex justify-center gap-4 text-xs text-fg-muted">
          <Link href="/help#1-getting-in" className="touch flex items-center underline">
            How to get in
          </Link>
          <Link href="/help#7-privacy-what-apta-stores-and-deleting-it" className="touch flex items-center underline">
            Privacy
          </Link>
        </div>
      </div>
    </div>
  );
}
