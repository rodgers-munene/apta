"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState, type MutableRefObject } from "react";

import { fetchOk, ScaledPreview } from "@/components/review/PdfTab";
import { Button, cn, Kbd, StatePanel, Table, TBody, Td, Th, THead, Tr, useToast } from "@/components/ui";
import { ApiError, client, unwrap, urls } from "@/lib/api";
import { importCvFile, keys, useActivateCv, useCreateCv, useCv, useCvVersions } from "@/lib/queries";
import type { MasterCVData, MasterCVVersion } from "@/lib/types";

import { clone, same, serverErrors } from "../form";
import { CvForm, cleanCv, normalizeCv, validateCv } from "./CvEditor";
import { diffCv, type Change } from "./diff";

type Panel = { kind: "preview"; id: string } | { kind: "diff"; a: string; b: string } | { kind: "edit" };

export type Editing = {
  /** The version the edit started from (none for an import with no CV yet). */
  fromId?: string;
  fromLabel: string;
  base: MasterCVData;
  draft: MasterCVData;
  label: string;
  activate: boolean;
  /** Where an import came from ("file" for JSON, "read" for a PDF or Word CV read by Groq). */
  source?: "file" | "read";
  /** Things to check that the reading flagged (missing dates, guessed months…). */
  notes?: string[];
};

const fmtDate = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

function downloadJson(data: unknown, name: string) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2) + "\n"], { type: "application/json" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** The CV body in an uploaded file: master_cv.json itself, or a saved version ({data: …}). */
export function parseCvFile(text: string): MasterCVData {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch (e) {
    throw new Error(`Not valid JSON: ${(e as Error).message}`);
  }
  const obj = raw as Record<string, unknown> | null;
  const body = obj && typeof obj === "object" && !("basics" in obj) && "data" in obj ? obj.data : obj;
  const b = body as Record<string, unknown> | null;
  if (!b || typeof b !== "object" || !b.basics || typeof b.basics !== "object") {
    throw new Error("This doesn't look like a master CV: there is no `basics` section.");
  }
  return normalizeCv(b as MasterCVData);
}

/**
 * The master CV every draft is tailored from: its versions, a diff between any two,
 * a preview with the resume template, JSON import/export, and the editor. Saving
 * always makes a new version, so drafts keep the version they cite.
 */
export function CvSection({
  onDirty,
  saveRef,
}: {
  onDirty: (dirty: boolean) => void;
  saveRef: MutableRefObject<(() => void) | null>;
}) {
  const versions = useCvVersions();
  const list = useMemo(() => versions.data ?? [], [versions.data]);
  const active = list.find((v) => v.is_active);
  const [panel, setPanel] = useState<Panel | null>(null);
  const [checked, setChecked] = useState<string[]>([]);
  const [editing, setEditing] = useState<Editing | null>(null);
  const toast = useToast();
  const qc = useQueryClient();
  const activate = useActivateCv();
  const fileInput = useRef<HTMLInputElement>(null);
  const docInput = useRef<HTMLInputElement>(null);
  const [reading, setReading] = useState<string | null>(null);

  const dirty = !!editing && (!same(editing.draft, editing.base) || !editing.fromId);
  useEffect(() => onDirty(dirty), [dirty, onDirty]);

  // Default to previewing the active version once the list loads.
  const shown: Panel | null = panel ?? (active ? { kind: "preview", id: active.id } : null);

  const loadCv = (id: string) =>
    qc.fetchQuery({
      queryKey: keys.cv(id),
      queryFn: ({ signal }) => unwrap(client.GET("/cv/{cv_id}", { params: { path: { cv_id: id } }, signal })),
      staleTime: Infinity,
    });

  const okToReplace = () => !dirty || window.confirm("Discard the unsaved CV edits?");

  const startEdit = async (v: MasterCVVersion) => {
    if (editing && editing.fromId === v.id && dirty) return setPanel({ kind: "edit" });
    if (!okToReplace()) return;
    try {
      const cv = await loadCv(v.id);
      const data = normalizeCv(cv.data);
      setEditing({
        fromId: v.id,
        fromLabel: `v${v.version}`,
        base: data,
        draft: clone(data),
        label: v.label,
        activate: true,
      });
      setPanel({ kind: "edit" });
    } catch (e) {
      toast(`Couldn't load v${v.version}: ${(e as Error).message}`, "error");
    }
  };

  const importFile = async (file: File) => {
    if (!okToReplace()) return;
    try {
      const data = parseCvFile(await file.text());
      // Compare with the active version, so the review shows what the file changes.
      const base = active ? normalizeCv((await loadCv(active.id)).data) : data;
      const label = `Imported ${file.name.replace(/\.json$/i, "")}`.slice(0, 120);
      setEditing({
        fromId: undefined,
        fromLabel: active ? `v${active.version}` : "nothing",
        base,
        draft: data,
        label,
        activate: true,
        source: "file",
      });
      setPanel({ kind: "edit" });
      toast("Imported. Review the changes, then save as a new version.", "ok");
    } catch (e) {
      toast(`Couldn't import ${file.name}: ${(e as Error).message}`, "error");
    }
  };

  const readDocument = async (file: File) => {
    if (!okToReplace()) return;
    setReading(file.name);
    try {
      const res = await importCvFile(file);
      const data = normalizeCv(res.data as unknown as MasterCVData);
      const base = active ? normalizeCv((await loadCv(active.id)).data) : data;
      setEditing({
        fromId: undefined,
        fromLabel: active ? `v${active.version}` : "nothing",
        base,
        draft: data,
        label: `From ${file.name}`.slice(0, 120),
        activate: true,
        source: "read",
        notes: res.warnings,
      });
      setPanel({ kind: "edit" });
      toast("Read. Check every field against your CV, then save it as a new version.", "ok");
    } catch (e) {
      toast(`Couldn't read ${file.name}: ${(e as Error).message}`, "error");
    } finally {
      setReading(null);
    }
  };

  const exportJson = async (v: MasterCVVersion) => {
    try {
      downloadJson((await loadCv(v.id)).data, "master_cv.json");
    } catch (e) {
      toast(`Couldn't export v${v.version}: ${(e as Error).message}`, "error");
    }
  };

  const toggle = (id: string) => setChecked((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id].slice(-2)));

  const compare = () => {
    const [a, b] = [...checked].sort(
      (x, y) => (list.find((v) => v.id === x)?.version ?? 0) - (list.find((v) => v.id === y)?.version ?? 0),
    );
    setPanel({ kind: "diff", a, b });
  };

  if (versions.isPending) return <StatePanel loading title="Loading CV versions…" />;
  if (versions.isError)
    return (
      <StatePanel
        tone="danger"
        title="Couldn't load the CV versions."
        actions={<Button onClick={() => void versions.refetch()}>Retry</Button>}
      >
        {versions.error.message}
      </StatePanel>
    );

  return (
    <section aria-label="Master CV" className="px-6 py-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-semibold">Master CV</h2>
        <p className="text-xs text-fg-muted">
          Every draft is tailored from the active version. Saving makes a new version; old ones never change, so past
          drafts keep their evidence.
        </p>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={checked.length !== 2} onClick={compare}>
          Compare selected
        </Button>
        <Button size="sm" disabled={!active} onClick={() => active && void startEdit(active)}>
          Edit active version
        </Button>
        <Button size="sm" disabled={!!reading} onClick={() => docInput.current?.click()}>
          {reading ? `Reading ${reading}…` : "Upload PDF or Word…"}
        </Button>
        <input
          ref={docInput}
          type="file"
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          className="hidden"
          aria-label="Upload a CV as PDF or Word"
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) void readDocument(f);
          }}
        />
        <Button size="sm" variant="ghost" onClick={() => fileInput.current?.click()}>
          Import JSON…
        </Button>
        <input
          ref={fileInput}
          type="file"
          accept="application/json,.json"
          className="hidden"
          aria-label="Import master_cv.json"
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) void importFile(f);
          }}
        />
        {editing && shown?.kind !== "edit" && (
          <Button size="sm" variant="ghost" className="text-accent" onClick={() => setPanel({ kind: "edit" })}>
            Back to the edit{dirty ? " (unsaved)" : ""}
          </Button>
        )}
      </div>

      {list.length === 0 ? (
        <StatePanel title="No CV yet.">
          Upload your CV as a PDF or Word file: it&apos;s read into the form for you to check and save.
        </StatePanel>
      ) : (
        <div className="mt-2 max-h-64 overflow-auto rounded border border-border">
          <Table aria-label="CV versions">
            <THead>
              <tr>
                <Th className="w-8">
                  <span className="sr-only">Compare</span>
                </Th>
                <Th>Version</Th>
                <Th>Label</Th>
                <Th className="max-sm:hidden">Saved</Th>
                <Th className="text-right max-sm:hidden">Drafts</Th>
                <Th>Status</Th>
                <Th />
              </tr>
            </THead>
            <TBody>
              {list.map((v) => {
                const isShown =
                  (shown?.kind === "preview" && shown.id === v.id) ||
                  (shown?.kind === "diff" && (shown.a === v.id || shown.b === v.id));
                return (
                  <Tr key={v.id} selected={isShown} data-version={v.version}>
                    <Td>
                      <label className="flex justify-center">
                        <input
                          type="checkbox"
                          aria-label={`Compare v${v.version}`}
                          checked={checked.includes(v.id)}
                          onChange={() => toggle(v.id)}
                        />
                      </label>
                    </Td>
                    <Td className="font-mono">v{v.version}</Td>
                    <Td className="max-w-56 truncate max-sm:max-w-20" title={v.label}>
                      {v.label}
                    </Td>
                    <Td className="text-fg-muted max-sm:hidden">{fmtDate(v.created_at)}</Td>
                    <Td className="text-right font-mono max-sm:hidden" data-testid="drafts">
                      {v.drafts}
                    </Td>
                    <Td>
                      {v.is_active ? (
                        <span className="text-xs font-medium text-ok">Active</span>
                      ) : (
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={activate.isPending}
                          aria-label={`Make v${v.version} active`}
                          onClick={() =>
                            activate.mutate(v.id, {
                              onSuccess: () => toast(`v${v.version} is now active. New drafts use it.`, "ok"),
                            })
                          }
                        >
                          Make active
                        </Button>
                      )}
                    </Td>
                    <Td className="text-right max-sm:whitespace-normal">
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={`Preview v${v.version}`}
                        onClick={() => setPanel({ kind: "preview", id: v.id })}
                      >
                        Preview
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={`Edit from v${v.version}`}
                        onClick={() => void startEdit(v)}
                      >
                        Edit
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={`Download v${v.version} as JSON`}
                        onClick={() => void exportJson(v)}
                      >
                        JSON
                      </Button>
                    </Td>
                  </Tr>
                );
              })}
            </TBody>
          </Table>
        </div>
      )}

      <div className="mt-4">
        {shown?.kind === "preview" && <VersionPreview version={list.find((v) => v.id === shown.id)} />}
        {shown?.kind === "diff" && (
          <VersionDiff a={list.find((v) => v.id === shown.a)} b={list.find((v) => v.id === shown.b)} />
        )}
        {editing && (
          <div hidden={shown?.kind !== "edit"}>
            <EditPanel
              editing={editing}
              setEditing={setEditing}
              saveRef={saveRef}
              visible={shown?.kind === "edit"}
              onSaved={(id) => {
                setEditing(null);
                setChecked([]);
                setPanel({ kind: "preview", id });
              }}
              onDiscard={() => {
                setEditing(null);
                setPanel(null);
              }}
            />
          </div>
        )}
      </div>
    </section>
  );
}

// --- preview -------------------------------------------------------------------------

function VersionPreview({ version: v }: { version: MasterCVVersion | undefined }) {
  if (!v) return null;
  return (
    <div className="flex h-[70vh] flex-col rounded border border-border" data-testid="cv-preview">
      <p className="flex flex-wrap items-center gap-x-3 border-b border-border px-3 py-1.5 text-xs text-fg-muted">
        <span className="font-medium text-fg">
          v{v.version} · {v.label}
        </span>
        <span>The whole CV with the resume template, untailored.</span>
        <a className="ml-auto text-accent hover:underline" href={urls.cvPdf(v.id)} target="_blank" rel="noreferrer">
          Open PDF
        </a>
        <a className="text-accent hover:underline" href={urls.cvPdf(v.id, true)} download>
          Download PDF
        </a>
      </p>
      <ScaledPreview queryKey={["cv", v.id, "preview"]} load={(signal) => fetchOk(urls.cvPreview(v.id), signal)} />
    </div>
  );
}

// --- diff ----------------------------------------------------------------------------

function VersionDiff({ a, b }: { a: MasterCVVersion | undefined; b: MasterCVVersion | undefined }) {
  const ca = useCv(a?.id);
  const cb = useCv(b?.id);
  if (!a || !b) return null;
  if (ca.isError || cb.isError)
    return (
      <StatePanel tone="danger" title="Couldn't load the versions.">
        {(ca.error ?? cb.error)?.message}
      </StatePanel>
    );
  if (!ca.data || !cb.data) return <StatePanel loading title="Comparing…" />;
  return (
    <div data-testid="cv-diff">
      <h3 className="mb-2 text-xs font-semibold">
        v{a.version} → v{b.version}
      </h3>
      <ChangeList changes={diffCv(ca.data.data, cb.data.data)} />
    </div>
  );
}

const KIND_CLS: Record<Change["kind"], string> = {
  added: "text-ok",
  removed: "text-danger",
  changed: "text-warn",
};

function ChangeList({ changes }: { changes: Change[] }) {
  if (changes.length === 0) return <p className="text-xs text-fg-muted">No differences.</p>;
  return (
    <ul className="divide-y divide-border rounded border border-border text-xs" aria-label="Changes">
      {changes.map((c, i) => (
        <li key={i} className="grid grid-cols-[5rem_minmax(10rem,16rem)_1fr] gap-2 px-2 py-1" data-kind={c.kind}>
          <span className={cn("font-medium", KIND_CLS[c.kind])}>{c.kind}</span>
          <span className="text-fg-muted">{c.where}</span>
          <span className="min-w-0 break-words whitespace-pre-wrap">
            {c.before !== undefined && c.before !== "" && (
              <del className="text-danger/80 decoration-danger/50">{c.before}</del>
            )}
            {c.before && c.after ? " → " : null}
            {c.after !== undefined && c.after !== "" && <ins className="text-ok no-underline">{c.after}</ins>}
          </span>
        </li>
      ))}
    </ul>
  );
}

// --- edit ----------------------------------------------------------------------------

export function EditPanel({
  editing,
  setEditing,
  saveRef,
  visible,
  onSaved,
  onDiscard,
}: {
  editing: Editing;
  setEditing: (f: (e: Editing | null) => Editing | null) => void;
  saveRef: MutableRefObject<(() => void) | null>;
  visible: boolean;
  onSaved: (id: string) => void;
  onDiscard: () => void;
}) {
  const toast = useToast();
  const create = useCreateCv();
  const [server, setServer] = useState<Record<string, string>>({});
  const [tried, setTried] = useState(false);
  const [showChanges, setShowChanges] = useState(!editing.fromId);
  const [previewOf, setPreviewOf] = useState<MasterCVData | null>(null);

  const local = useMemo(() => validateCv(editing.draft), [editing.draft]);
  const touched = useMemo(
    () =>
      Object.fromEntries(
        Object.entries(local).filter(([p]) => {
          const get = (o: unknown) =>
            p.split(".").reduce<unknown>((x, k) => (x == null ? undefined : (x as Record<string, unknown>)[k]), o);
          const now = get(editing.draft);
          const before = get(editing.base);
          // A just-added, still empty item isn't an error yet (it is on save).
          if (before === undefined && (now === "" || now === undefined)) return false;
          return !same(now, before);
        }),
      ),
    [local, editing.draft, editing.base],
  );
  const errors = { ...server, ...(tried ? local : touched) };
  const changes = useMemo(() => diffCv(editing.base, editing.draft), [editing.base, editing.draft]);
  const general = server._;

  const save = () => {
    if (create.isPending) return;
    setTried(true);
    if (!editing.label.trim()) return toast("Not saved: give the version a label.", "error");
    const bad = Object.keys(local);
    if (bad.length) {
      document.querySelector(`[data-field="${bad[0]}"] :is(input,textarea)`)?.scrollIntoView({ block: "center" });
      return toast(`Not saved: ${bad.length} field${bad.length > 1 ? "s need" : " needs"} fixing.`, "error");
    }
    create.mutate(
      { label: editing.label.trim(), activate: editing.activate, data: cleanCv(editing.draft) },
      {
        onSuccess: (cv) => {
          toast(`Saved v${cv.version}${cv.is_active ? "; new drafts use it" : ""}.`, "ok");
          onSaved(cv.id);
        },
        onError: (e) => {
          const errs: Record<string, string> = {};
          if (e instanceof ApiError && e.status === 422) {
            for (const [k, msg] of Object.entries(serverErrors(e.detail))) {
              const p = k.replace(/^data\.?/, "");
              errs[p || "_"] = msg;
            }
          }
          setServer(errs);
          toast(`Not saved: ${e.message}`, "error");
        },
      },
    );
  };
  saveRef.current = visible ? save : null;

  const update = (patch: Partial<Editing>) => setEditing((e) => (e ? { ...e, ...patch } : e));

  return (
    <div aria-label="Edit CV" role="region">
      <div className="sticky top-0 z-10 -mx-6 flex flex-wrap items-end gap-3 border-b border-border bg-bg px-6 py-2">
        <div className="grid gap-0.5">
          <label htmlFor="cv-label" className="text-xs text-fg-muted">
            Version label
          </label>
          <input
            id="cv-label"
            className="h-7 w-56 rounded border border-border bg-bg px-2 text-xs outline-none focus:border-accent"
            value={editing.label}
            maxLength={120}
            onChange={(e) => update({ label: e.target.value })}
          />
        </div>
        <label className="inline-flex h-7 items-center gap-1.5 text-xs">
          <input type="checkbox" checked={editing.activate} onChange={(e) => update({ activate: e.target.checked })} />
          Make it the active version
        </label>
        <span className="text-xs text-fg-muted" data-testid="cv-edit-state">
          {editing.fromId
            ? `Editing a copy of ${editing.fromLabel}`
            : `${editing.source === "read" ? "Read from your file" : "Imported file"}, compared with ${editing.fromLabel}`}
          {" · "}
          <button type="button" className="text-accent hover:underline" onClick={() => setShowChanges((s) => !s)}>
            {changes.length} change{changes.length === 1 ? "" : "s"}
          </button>
        </span>
        <div className="ml-auto flex items-center gap-2">
          <Button size="sm" variant="ghost" onClick={() => setPreviewOf(previewOf ? null : cleanCv(editing.draft))}>
            {previewOf ? "Hide preview" : "Preview edits"}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              if (!same(editing.draft, editing.base) && !window.confirm("Discard the unsaved CV edits?")) return;
              onDiscard();
            }}
          >
            Discard
          </Button>
          <Button size="sm" variant="primary" disabled={create.isPending} onClick={save}>
            {create.isPending ? "Saving…" : "Save as new version"} <Kbd keys="mod+s" inverse className="ml-1" />
          </Button>
        </div>
      </div>

      {general && (
        <p role="alert" className="mt-2 text-xs text-danger">
          {general}
        </p>
      )}
      {!!editing.notes?.length && (
        <div className="mt-2 rounded border border-warn/40 bg-warn/5 px-3 py-2 text-xs" data-testid="cv-import-notes">
          <p className="font-medium">Check these before saving:</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4">
            {editing.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </div>
      )}
      {editing.source === "read" && !editing.notes?.length && (
        <p className="mt-2 text-xs text-fg-muted" data-testid="cv-import-notes">
          Read by Groq. It copies, it doesn&apos;t write, but check every field against your CV before saving.
        </p>
      )}
      {showChanges && (
        <div className="mt-2" data-testid="cv-edit-changes">
          <ChangeList changes={changes} />
        </div>
      )}
      {previewOf && (
        <div className="mt-2 flex h-[70vh] flex-col rounded border border-border" data-testid="cv-edit-preview">
          <ScaledPreview
            queryKey={["cv", "unsaved-preview", previewOf]}
            load={(signal) =>
              fetchOk(urls.cvUnsavedPreview, signal, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(previewOf),
              })
            }
          />
        </div>
      )}

      <CvForm
        draft={editing.draft}
        base={editing.base}
        errors={errors}
        onChange={(next, path) => {
          update({ draft: next });
          setServer((s) => {
            const keep = Object.entries(s).filter(([k]) => k !== path && !k.startsWith(path + "."));
            return keep.length === Object.keys(s).length ? s : Object.fromEntries(keep);
          });
        }}
      />
    </div>
  );
}
