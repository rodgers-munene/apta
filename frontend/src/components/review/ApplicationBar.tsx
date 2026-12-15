"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { dayToTime, localDate, relativeDay, shortDate } from "@/components/applications/labels";
import { Button, cn, Dialog, Kbd, StatusBadge, useToast } from "@/components/ui";
import { useHotkeys } from "@/lib/hotkeys";
import { useCreateApplication, useJobApplication, useRepinApplication } from "@/lib/queries";
import type { ApplicationCreate, Job } from "@/lib/types";

/**
 * Under the header of an approved job: record that you applied (a), or where the application stands.
 * After a reopen and a new approval, it offers to pin the newer revision as what was sent.
 */
export function ApplicationBar({ job, approvedRevision }: { job: Job; approvedRevision?: number }) {
  const app = useJobApplication(job.id);
  const repin = useRepinApplication();
  const [recording, setRecording] = useState(false);
  const [repinning, setRepinning] = useState(false);
  const toast = useToast();

  useHotkeys(
    [
      {
        keys: "a",
        description: "Record that you applied (approved job)",
        group: "Review",
        handler: () =>
          app.data
            ? toast(`Already recorded: ${app.data.status} since ${shortDate(app.data.status_changed_at)}.`)
            : setRecording(true),
      },
    ],
    [app.data],
  );

  if (app.isPending) return null;
  const a = app.data;
  const newer = a && approvedRevision !== undefined && approvedRevision !== a.revision ? approvedRevision : null;

  const doRepin = () => {
    if (!a || repin.isPending) return;
    repin.mutate(a.id, {
      onSuccess: (b) => {
        setRepinning(false);
        toast(`The application now has r${b.revision}'s PDF.`, "ok");
      },
    });
  };
  return (
    <div
      className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border bg-bg-subtle px-4 py-1.5 text-xs"
      data-testid="application-bar"
    >
      {a ? (
        <>
          <span className="text-fg-muted">Application</span>
          <StatusBadge status={a.status} />
          <span>
            applied {shortDate(a.applied_at)}
            {a.channel ? ` via ${a.channel}` : ""} · sent r{a.revision}
          </span>
          {newer !== null && (
            <Button size="sm" onClick={() => setRepinning(true)} data-testid="repin">
              Sent r{newer} instead?
            </Button>
          )}
          {a.follow_up_on && (
            <span className={cn(a.follow_up_due ? "text-warn" : "text-fg-muted")}>
              follow up {relativeDay(a.follow_up_on)}
            </span>
          )}
          <Link
            href={`/applications?q=${encodeURIComponent(job.company)}`}
            className="touch ml-auto flex items-center text-fg-muted hover:text-fg"
          >
            Open in Applications →
          </Link>
        </>
      ) : (
        <>
          <span className="text-fg-muted">Not applied yet. Send the PDF, then record it here.</span>
          <Button size="sm" variant="primary" className="ml-auto" onClick={() => setRecording(true)}>
            Record application <Kbd keys="a" inverse />
          </Button>
        </>
      )}
      <Dialog open={recording} onClose={() => setRecording(false)} title="Record application">
        {recording && <RecordForm job={job} onClose={() => setRecording(false)} />}
      </Dialog>
      <Dialog open={repinning} onClose={() => setRepinning(false)} title={`Use r${newer ?? ""}'s PDF for this application?`}>
        <p className="mb-2 text-xs text-fg-muted">
          The application has r{a?.revision}&apos;s PDF. Do this if you sent r{newer}, for example after fixing the
          resume and sending it again.
        </p>
        <p className="mb-3 text-xs text-fg-muted">
          r{a?.revision}&apos;s copy is removed from the application. Its status, dates and notes stay the same.
        </p>
        {repin.isError && (
          <p role="alert" className="mb-3 text-xs text-danger">
            {repin.error.message}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button onClick={() => setRepinning(false)}>Cancel</Button>
          <Button variant="primary" data-autofocus disabled={repin.isPending} onClick={doRepin}>
            {repin.isPending ? "Saving…" : `Use r${newer ?? ""}`}
          </Button>
        </div>
      </Dialog>
    </div>
  );
}

const field = "h-7 w-full rounded border border-border bg-bg px-2 placeholder:text-fg-muted";

function RecordForm({ job, onClose }: { job: Job; onClose: () => void }) {
  const toast = useToast();
  const create = useCreateApplication();
  const today = localDate();

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const text = (k: string) => String(f.get(k) ?? "").trim();
    const body: ApplicationCreate = {
      applied_at: dayToTime(text("applied_on")),
      channel: text("channel") || null,
      applied_url: text("applied_url") || null,
      follow_up_on: text("follow_up_on") || null,
      notes: text("notes"),
    };
    await create.mutateAsync({ jobId: job.id, body });
    onClose();
    toast(`Recorded: applied to ${job.company}.`, "ok");
  };

  return (
    <form
      onSubmit={(e) => void submit(e).catch(() => {})}
      onKeyDown={(e) => {
        if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
          e.preventDefault();
          e.currentTarget.requestSubmit();
        }
      }}
      className="grid gap-2"
    >
      <div className="grid gap-2 sm:grid-cols-2">
        <input
          name="channel"
          maxLength={100}
          list="apta-channels"
          placeholder="Where: company site, LinkedIn, email…"
          aria-label="Channel"
          data-autofocus
          className={field}
        />
        <datalist id="apta-channels">
          <option value="Company site" />
          <option value="LinkedIn" />
          <option value="Email" />
          <option value="Referral" />
        </datalist>
        <input
          name="applied_url"
          type="url"
          defaultValue={job.source_url ?? ""}
          placeholder="Application URL (optional)"
          aria-label="Application URL"
          className={field}
        />
        <label className="grid gap-0.5 text-xs text-fg-muted">
          Applied on
          <input name="applied_on" type="date" defaultValue={today} max={today} required className={field} />
        </label>
        <label className="grid gap-0.5 text-xs text-fg-muted">
          Follow up on (optional)
          <input name="follow_up_on" type="date" min={today} aria-label="Follow up on" className={field} />
        </label>
      </div>
      <textarea
        name="notes"
        rows={3}
        placeholder="Notes (optional): contact, reference number…"
        aria-label="Notes"
        className="w-full resize-y rounded border border-border bg-bg p-2 placeholder:text-fg-muted"
      />
      <p className="text-xs text-fg-muted">The approved PDF is pinned as what you sent.</p>
      {create.error && (
        <p role="alert" className="text-danger">
          {create.error.message}
        </p>
      )}
      <div className="flex items-center justify-end gap-2">
        <Button variant="ghost" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={create.isPending}>
          {create.isPending ? "Recording…" : "Record"} <Kbd keys="mod+enter" inverse />
        </Button>
      </div>
    </form>
  );
}
