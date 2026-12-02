"use client";

import { useSyncExternalStore } from "react";

/** Phone width: below Tailwind's `sm` breakpoint (640 px). Keep in step with `max-sm:` classes. */
export const PHONE_QUERY = "(max-width: 639.98px)";

const subscribe = (cb: () => void) => {
  const mq = window.matchMedia(PHONE_QUERY);
  mq.addEventListener("change", cb);
  return () => mq.removeEventListener("change", cb);
};

/**
 * True on a phone-sized screen. False during SSR, so the first render matches the server
 * and the phone layout takes over right after hydration.
 */
export const useIsMobile = () =>
  useSyncExternalStore(
    subscribe,
    () => window.matchMedia(PHONE_QUERY).matches,
    () => false,
  );
