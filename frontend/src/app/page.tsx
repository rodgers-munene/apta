// Phase 3: data-dense job queue (title, company, status, match score, fetched_on),
// with j/k navigation and Enter to open the review screen.
export default function QueuePage() {
  return (
    <div className="p-4">
      <h1 className="text-sm font-semibold">Queue</h1>
      <p className="mt-1 text-fg-muted">No jobs yet.</p>
    </div>
  );
}
