// Display names for where a job came from and where it can be done from.
import type { Job, JobListItem } from "./types";

type RemoteScope = NonNullable<Job["remote_scope"]>;

const SOURCE_NAMES: Record<string, string> = {
  manual: "Added by hand",
  remotive: "Remotive",
  weworkremotely: "We Work Remotely",
  remoteok: "Remote OK",
  jobindex: "JobIndex",
  jobindex_kenya: "JobIndex Kenya",
  glassdoor: "Glassdoor alert",
  greenhouse: "Greenhouse",
  lever: "Lever",
  ashby: "Ashby",
  workable: "Workable",
  workingnomads: "Working Nomads",
  arbeitnow: "Arbeitnow",
  hn_hiring: "HN Who is hiring",
  alerts: "Alert emails",
  sample: "Sample",
};

/** "Nov 12" plus "6 days ago" for a tooltip; dashes when the source gave no date. */
export function postedLabel(iso?: string | null, now: Date = new Date()): { text: string; title: string } {
  if (!iso) return { text: "–", title: "The source gave no posting date" };
  const d = new Date(iso);
  const days = Math.max(0, Math.floor((now.getTime() - d.getTime()) / 86_400_000));
  return {
    text: d.toLocaleDateString(undefined, { month: "short", day: "numeric" }),
    title: `Posted ${d.toLocaleDateString()} (${days === 0 ? "today" : days === 1 ? "1 day ago" : `${days} days ago`})`,
  };
}

export function sourceLabel(source: string): string {
  return SOURCE_NAMES[source] ?? source.replace(/_/g, " ");
}

const REMOTE: Record<RemoteScope, string> = {
  worldwide: "Remote, worldwide",
  region: "Remote, within a region",
  country: "Remote, named countries",
  onsite: "On-site or hybrid",
  unknown: "Remote scope unclear",
};

export function remoteLabel(scope: Job["remote_scope"]): string | null {
  return scope ? REMOTE[scope] : null;
}

/** The pre-filter score's reasons, one per line, for a tooltip. */
export function scoreReasons(job: Pick<JobListItem, "prefilter_score" | "prefilter_why" | "rejected_because">): string {
  if (job.prefilter_score == null) return "No pre-filter score (added by hand).";
  const lines = [`Pre-filter score ${job.prefilter_score}/100`, ...(job.prefilter_why ?? []).map((w) => `• ${w}`)];
  if (job.rejected_because?.length) lines.push("Rejected because:", ...job.rejected_because.map((r) => `• ${r}`));
  return lines.join("\n");
}
