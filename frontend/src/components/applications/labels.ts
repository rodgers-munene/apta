import type { ApplicationStatus } from "@/lib/types";

export const APP_STATUSES: readonly ApplicationStatus[] = ["applied", "interviewing", "offer", "rejected", "withdrawn"];

/** Keys that move an application on, on the Applications view. */
export const STATUS_KEYS: Partial<Record<ApplicationStatus, string>> = {
  interviewing: "i",
  offer: "o",
  rejected: "x",
  withdrawn: "w",
};

/** Today in the browser's time zone, as YYYY-MM-DD (what <input type="date"> uses). */
export function localDate(d = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** A day picked in a date input, sent as a time: today means "now", any other day midday local time. */
export function dayToTime(day: string): string | null {
  if (!day || day === localDate()) return null;
  return `${day}T12:00:00`;
}

export function shortDate(iso: string): string {
  return localDate(new Date(iso));
}

/** "today", "in 3 days", "2 days ago" for a YYYY-MM-DD follow-up. */
export function relativeDay(day: string): string {
  const [y, m, d] = day.split("-").map(Number);
  const t = new Date();
  const diff = Math.round((Date.UTC(y, m - 1, d) - Date.UTC(t.getFullYear(), t.getMonth(), t.getDate())) / 86_400_000);
  if (diff === 0) return "today";
  if (diff === 1) return "tomorrow";
  if (diff === -1) return "yesterday";
  return diff > 0 ? `in ${diff} days` : `${-diff} days ago`;
}
