// Phase 3: split review screen.
// Left: source job description. Right: editable TailoredContent bullets.
// Actions: edit, regenerate, approve, download PDF.
export default async function ReviewPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <div className="grid h-full grid-cols-2 divide-x divide-border">
      <section className="overflow-auto p-4">
        <h2 className="text-xs font-medium uppercase text-fg-muted">Job description</h2>
        <p className="mt-2 font-mono text-fg-muted">{id}</p>
      </section>
      <section className="overflow-auto p-4">
        <h2 className="text-xs font-medium uppercase text-fg-muted">Tailored draft</h2>
      </section>
    </div>
  );
}
