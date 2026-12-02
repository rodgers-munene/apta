"use client";

import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";

import { Button, cn, Kbd, Spinner, StatusBadge, useToast } from "@/components/ui";
import { PdfActions } from "@/components/review/PdfActions";
import { urls } from "@/lib/api";
import {
  useApplication,
  useChangeApplicationStatus,
  useUndoApplicationStatus,
  useUpdateApplication,
} from "@/lib/queries";

import { relativeDay, shortDate, STATUS_KEYS } from "./labels";

export type DetailHandle = { focusNotes: () => void; focusFollowUp: () => void };

/** One application: what was sent, its dated history, notes and the next follow-up. */
export const ApplicationDetail = forwardRef<DetailHandle, { id: string; onOpenJob: () => void }>(
  function ApplicationDetail({ id, onOpenJob }, ref) {
    const toast = useToast();
    const app = useApplication(id);
    const save = useUpdateApplication();
    const change = useChangeApplicationStatus();
    const undo = useUndoApplicationStatus();
    const notesRef = useRef<HTMLTextAreaElement>(null);
    const followRef = useRef<HTMLInputElement>(null);
    useImperativeHandle(ref, () => ({
      focusNotes: () => notesRef.current?.focus(),
      focusFollowUp: () => followRef.current?.focus(),
    }));

    // Notes are typed locally and saved when you leave the field.
    const [notes, setNotes] = useState<string | null>(null);
    const a = app.data;
    useEffect(() => setNotes(null), [a?.notes]);

    if (!a) return <div className="p-4 text-xs text-fg-muted">{app.isError ? app.error.message : <Spinner />}</div>;

    const saveNotes = () => {
      if (notes === null || notes.trim() === a.notes) return setNotes(null);
      save.mutate({ id, body: { notes } }, { onSuccess: () => toast("Notes saved.", "ok") });
    };

    return (
      <div className="grid gap-3 p-4 text-xs">
        <div>
          <div className="flex items-center gap-2">
            <StatusBadge status={a.status} />
            <button
              type="button"
              onClick={onOpenJob}
              className="min-w-0 truncate text-left text-sm font-semibold hover:underline max-sm:whitespace-normal"
              title="Open the job"
            >
              {a.title}
            </button>
          </div>
          <p className="mt-0.5 text-fg-muted">
            {a.company}
            {a.location ? ` · ${a.location}` : ""}
          </p>
        </div>

        <dl className="grid grid-cols-[6rem_1fr] gap-x-2 gap-y-1">
          <dt className="text-fg-muted">Applied</dt>
          <dd>
            {shortDate(a.applied_at)}
            {a.channel ? ` · ${a.channel}` : ""}
          </dd>
          {a.applied_url && (
            <>
              <dt className="text-fg-muted">Where</dt>
              <dd className="truncate">
                <a href={a.applied_url} target="_blank" rel="noreferrer" className="hover:underline">
                  {a.applied_url}
                </a>
              </dd>
            </>
          )}
          <dt className="text-fg-muted">Sent</dt>
          <dd className="flex flex-wrap items-center gap-2">
            <span>r{a.revision}</span>
            <PdfActions
              queryKey={["applications", a.id, "pdf-blob"]}
              viewUrl={urls.applicationPdf(a.id, true)}
              downloadUrl={urls.applicationPdf(a.id)}
              filename={a.pdf_filename}
            />
          </dd>
        </dl>

        <div className="flex flex-wrap gap-1" role="group" aria-label="Change status">
          {a.next_statuses.map((s) => (
            <Button
              key={s}
              size="sm"
              disabled={change.isPending}
              onClick={() => change.mutate({ id, body: { status: s, note: "" } })}
            >
              {s} {STATUS_KEYS[s] && <Kbd keys={STATUS_KEYS[s]} />}
            </Button>
          ))}
          {a.can_undo && (
            <Button size="sm" variant="ghost" disabled={undo.isPending} onClick={() => undo.mutate(id)}>
              Undo {a.status} <Kbd keys="z" />
            </Button>
          )}
        </div>

        <label className="grid gap-1">
          <span className="flex items-center gap-1 text-fg-muted">
            Follow up on <Kbd keys="f" />
            {a.follow_up_on && (
              <span className={cn("ml-1", a.follow_up_due && "text-warn")}>{relativeDay(a.follow_up_on)}</span>
            )}
          </span>
          <span className="flex flex-wrap items-center gap-1">
            <input
              ref={followRef}
              type="date"
              aria-label="Follow-up date"
              value={a.follow_up_on ?? ""}
              disabled={a.status === "rejected" || a.status === "withdrawn"}
              onChange={(e) => save.mutate({ id, body: { follow_up_on: e.target.value || null } })}
              className="h-6 rounded border border-border bg-bg px-1 text-fg disabled:opacity-50"
            />
            {a.follow_up_on && (
              <Button size="sm" variant="ghost" onClick={() => save.mutate({ id, body: { follow_up_on: null } })}>
                Clear
              </Button>
            )}
          </span>
        </label>

        <label className="grid gap-1">
          <span className="flex items-center gap-1 text-fg-muted">
            Notes <Kbd keys="n" /> <span className="ml-auto">saved when you leave the field</span>
          </span>
          <textarea
            ref={notesRef}
            aria-label="Notes"
            rows={5}
            value={notes ?? a.notes}
            onChange={(e) => setNotes(e.target.value)}
            onBlur={saveNotes}
            className="w-full resize-y rounded border border-border bg-bg p-2 text-xs"
          />
        </label>

        <section aria-label="History">
          <h3 className="mb-1 text-fg-muted">History</h3>
          <ol className="grid gap-1" data-testid="history">
            {[...a.events].reverse().map((e) => (
              <li key={e.id} className="flex items-baseline gap-2">
                <span className="font-mono text-fg-muted">{shortDate(e.at)}</span>
                <span>{e.status}</span>
                {e.note && <span className="truncate text-fg-muted">{e.note}</span>}
              </li>
            ))}
          </ol>
        </section>
      </div>
    );
  },
);
