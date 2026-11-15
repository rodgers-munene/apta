"use client";

import { useState, type FormEvent } from "react";

import { Button, Dialog, Kbd, useToast } from "@/components/ui";
import { useCreateJob, useTailor } from "@/lib/queries";
import type { JobCreate } from "@/lib/types";

const field = "h-7 w-full rounded border border-border bg-bg px-2 placeholder:text-fg-muted";

/** Paste a job by hand. `onCreated` gets the new (or already known) job's id. */
export function NewJobDialog({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: (id: string) => void;
}) {
  return (
    <Dialog open={open} onClose={onClose} title="New job" className="w-[40rem]">
      {/* Mounted only while open, so every opening starts with an empty form. */}
      {open && <NewJobForm onClose={onClose} onCreated={onCreated} />}
    </Dialog>
  );
}

function NewJobForm({ onClose, onCreated }: { onClose: () => void; onCreated: (id: string) => void }) {
  const toast = useToast();
  const create = useCreateJob();
  const tailor = useTailor();
  const [tailorNow, setTailorNow] = useState(true);

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const text = (k: string) => String(f.get(k) ?? "").trim();
    const body: JobCreate = {
      title: text("title"),
      company: text("company"),
      location: text("location") || null,
      source: "manual",
      source_url: text("source_url") || null,
      description: text("description"),
    };
    const { job, created } = await create.mutateAsync(body);
    onCreated(job.id);
    onClose();
    if (!created) {
      toast(`Already in the queue: ${job.title} at ${job.company}`);
      return;
    }
    if (tailorNow) {
      tailor.mutate({ id: job.id });
      toast(`Added and tailoring: ${job.title}`, "ok");
    } else {
      toast(`Added: ${job.title}`, "ok");
    }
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
      <div className="grid grid-cols-2 gap-2">
        <input
          name="title"
          required
          maxLength={300}
          placeholder="Title"
          aria-label="Title"
          data-autofocus
          className={field}
        />
        <input name="company" required maxLength={200} placeholder="Company" aria-label="Company" className={field} />
        <input
          name="location"
          maxLength={200}
          placeholder="Location (optional)"
          aria-label="Location"
          className={field}
        />
        <input
          name="source_url"
          type="url"
          placeholder="Posting URL (optional)"
          aria-label="Posting URL"
          className={field}
        />
      </div>
      <textarea
        name="description"
        required
        rows={12}
        placeholder="Paste the job description"
        aria-label="Description"
        className="w-full resize-y rounded border border-border bg-bg p-2 placeholder:text-fg-muted"
      />
      {create.error && (
        <p role="alert" className="text-danger">
          {create.error.message}
        </p>
      )}
      <div className="flex items-center gap-3">
        <label className="flex items-center gap-1.5 text-fg-muted">
          <input type="checkbox" checked={tailorNow} onChange={(e) => setTailorNow(e.target.checked)} />
          Tailor right away
        </label>
        <Button variant="ghost" className="ml-auto" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={create.isPending}>
          {create.isPending ? "Adding…" : "Add job"} <Kbd keys="mod+enter" className="[&_kbd]:text-white/80" />
        </Button>
      </div>
    </form>
  );
}
