# Apta: Build Timeline

Weeks 1–3 are the core app (15 working days, 5 per week); Week 4 adds automatic job ingestion. Each day lists what to build and what "done" means for that day. The week-level exit criteria are the gate for starting the next phase.

**Day 0 (done, 2026-11-11):** monorepo scaffold, `docker-compose.yml`, FastAPI app with `/health`, SQLAlchemy models (`master_cvs`, `jobs`, `tailored_drafts`), initial Alembic migration, Pydantic shapes for the CV (`schemas/master_cv.py`) and the LLM output (`schemas/tailoring.py`), and the Next.js skeleton.

---

## Week 1: Backend & Intelligence (Phase 1)

### Day 1: Master CV API and seed data (done)
- Request/response schemas for the CV endpoints.
- `GET /cv/active`, `GET /cv/versions`, `GET /cv/{id}`.
- `POST /cv` validates against `MasterCVData`, inserts version N+1, and makes it the only active row in one transaction.
- `scripts/seed_cv.py` loads your real CV from `backend/data/master_cv.json`, with stable highlight ids such as `acme-latency`.
- **Done when:** your real CV is in the database, and an invalid payload returns 422 with a readable error.

### Day 2: Jobs API and test harness (done)
- `POST /jobs` (one job pasted by hand) and `POST /jobs/bulk`.
- Dedupe on `source_url`: re-ingesting the same posting returns the existing row.
- `GET /jobs` filters on `status` and `fetched_on`, sorts by date or match score, and paginates. `GET /jobs/{id}` returns one job.
- `PATCH /jobs/{id}` for status changes (reject or requeue), with only valid transitions allowed.
- pytest setup with a separate test database, a transaction rolled back per test, and an httpx `AsyncClient`.
- **Done when:** the jobs endpoints have tests and they pass.

### Day 3: Groq client and first prompt (done, 2026-11-12)
- `services/groq_client.py`: async client with a timeout, JSON mode (`response_format={"type": "json_object"}`) and backoff on 429/5xx.
- `prompts/tailor_v1.py`: system prompt that sends the job description, the master CV JSON, and the `TailoredContent` JSON schema. Hard rules in the prompt:
  - never invent employers, dates or metrics;
  - every bullet must cite `source_ids`;
  - mirror the job description's terminology only where the CV supports it.
- Validate the response with `TailoredContent.model_validate_json`. If validation fails, make one repair call that includes the validation errors.
- **Done when:** a script turns one real job description into a valid `TailoredContent`.

### Day 4: Tailoring pipeline (done, 2026-11-12)
- `services/tailoring.py` runs the full flow:
  1. Set the job to `analyzing`.
  2. Call the LLM.
  3. Check that every `source_ids` entry exists in the CV, and flag or drop bullets that cite unknown ids.
  4. Cross-check the LLM's `missing_keywords` against a plain keyword match.
  5. Insert the draft as revision N+1 and mark the previous draft `superseded`.
  6. Set the job to `in_review`. On any error, set it to `failed` and store the message in `error`.
- `POST /jobs/{id}/tailor` runs the pipeline as a FastAPI `BackgroundTask` and takes an optional `instructions` field for regenerating with guidance.
- **Done when:** tailoring a job leads to a draft row and the job moving to `in_review`. A forced failure leaves the job in `failed` with a readable error.

### Day 5: Prompt tuning and hardening (done, 2026-11-12)
- Run the pipeline on 8–10 real postings and read every output against the CV.
- Tune the prompt to `tailor_v2` if needed, and record `prompt_version` on each draft.
- Truncate or clean very long job descriptions (strip boilerplate and EEO text) to stay within the token budget.
- Log model, latency, token counts and validation retries for each call.
- Unit tests with a mocked Groq client covering a valid response, a repair path, a hallucinated `source_id`, and a timeout.
- **Week 1 exit:** real jobs produce trustworthy drafts with no invented facts, and every failure is visible in the database.

---

## Week 2: Document Generation (Phase 2)

### Day 6: ATS-friendly resume template (done, 2026-11-12)
- `templates/resume.html.j2` and `templates/resume.css`.
- ATS-friendly layout:
  - single column, standard section headings, no tables or columns for layout;
  - all content as real text, no icons;
  - `@page` size and margins set (Letter or A4).
- Render a static preview with sample data and iterate on typography and spacing.
- **Done when:** a sample resume renders cleanly at one page in a browser.

### Day 7: Rendering engine (done, 2026-11-12)
- `services/render.py` merges the master CV and draft `content` into a view model:
  - resolves each `ref_id` to the company, title and dates from the CV;
  - keeps the CV's chronological order;
  - puts `skills_to_emphasize` first in the skills section.
- Jinja2 environment with `autoescape=True` and `StrictUndefined`, so a missing field fails loudly instead of rendering blank.
- `GET /drafts/{id}/preview` returns the rendered HTML.
- **Done when:** any draft in the database renders to HTML with the correct data.

### Day 8: WeasyPrint PDF output (done, 2026-11-15)
- `services/pdf.py` renders HTML to PDF, bundling the fonts so local and Docker output match.
- Writes to `storage/pdfs/{job_id}/r{revision}.pdf`. Download filename: `Name_Company_Role.pdf`.
- Page-count check: warn when the resume runs over the target length (1–2 pages).
- **Done when:** the generated PDF matches the HTML preview.
- Verified on both real drafts: one A4 page each. The PDF is built from the preview's exact HTML, embeds only the bundled Liberation Sans, and a Chrome screenshot of the preview matches the rasterised PDF line for line.

### Day 9: Draft lifecycle endpoints (done, 2026-11-15)
- `GET /jobs/{id}/drafts` and `GET /drafts/{id}`.
- `PATCH /drafts/{id}/content` validates against `TailoredContent` and is allowed only while the draft's status is `draft`.
- `POST /drafts/{id}/approve`:
  - renders the PDF and sets `pdf_path` and `approved_at`;
  - locks the draft and sets the job to `approved`.
- `GET /drafts/{id}/pdf` streams the file with `FileResponse`. Cover letter available as plain text, or as a PDF if wanted.
- **Done when:** the full edit → approve → download flow works through `/docs` (Swagger).
- Verified against the running API and the real database on a throwaway copy of the real r2 draft, deleted afterwards:
  - the edit was saved (`edited: true`) and showed in the PDF text;
  - approve rendered one A4 page and set the job to `approved`;
  - the download was `application/pdf`;
  - editing, approving again and re-tailoring each returned 409.
- The cover letter is plain text for now. The cover-letter PDF stays optional (see the scope note below).

### Day 10: ATS verification, typed client, buffer (done, 2026-11-15)
- Extract text from the generated PDFs with `pypdf` and assert that every section and keyword is present and in reading order. This is the ATS check.
- Snapshot test of the rendered HTML.
- Generate frontend types from FastAPI's OpenAPI spec (`openapi-typescript`) to replace the hand-written `frontend/src/lib/types.ts`.
- The rest of the day is buffer for Week 1–2 slippage.
- **Week 2 exit:** every backend capability the dashboard needs exists and is tested, and PDFs pass the text-extraction check.
- Done:
  - **`services/ats.py`** extracts the PDF text with pypdf and checks that everything on the resume is there and in reading order, and that the matched keywords appear. It runs on every PDF; problems become warnings.
  - **Fixed a wrapped-heading bug.** A long heading that wrapped (an education entry in the real CV) put the dates mid-heading for line-by-line parsers. The dates now sit on the heading's last line.
  - **Snapshot tests** cover the resume HTML and the view model.
  - **`frontend/openapi.json`** is exported by `scripts/export_openapi.py`; a test fails while it is stale. `pnpm gen:api` writes `src/lib/api-schema.d.ts`, and `types.ts` gives the generated schemas short names.
- Verified on both real drafts: one page each, all text extracted in order.
  - r2 has one advisory warning: it claims "REST APIs" as a matched keyword, but its bullets say "RESTful APIs".
  - 160 tests pass in the container.

---

## Week 3: Review Dashboard (Phase 3)

### Day 11: Frontend foundations (done, 2026-11-15)
- Typed API client from the generated OpenAPI types, plus TanStack Query for fetching, mutations and polling.
- UI building blocks in `components/ui`: `Button`, `StatusBadge`, `Kbd`, `Table`, `Dialog`, `Toast`.
- `useHotkeys` hook for app-wide keyboard shortcuts, plus a `?` cheat-sheet overlay.
- **Done when:** the app shows live data from `/jobs`, and the shortcut system works.
- Done:
  - **`lib/api.ts`** is an `openapi-fetch` client typed by the generated `paths`. `unwrap()` turns FastAPI's `detail` into an `ApiError` with a readable message.
  - **`lib/queries.ts`** has a TanStack Query hook for every endpoint the UI uses. Job lists and jobs poll every 2 s while something is being tailored, and stop otherwise.
  - **`components/ui`** has `Button`, `StatusBadge`, `Kbd`, `Table`, `Dialog` (native `<dialog>`) and `Toast`. Failed mutations and failed background refreshes show a toast.
  - **`lib/hotkeys.tsx`** provides `useHotkeys`: one window listener, the latest-mounted binding wins, typing in inputs is ignored, and only dialog-safe keys fire while a dialog is open. `?` (or the header button) opens a cheat sheet built from the registered bindings.
  - **The queue page** shows live `/jobs` data; `r` refreshes it.
- Verified in headless Chromium against the running API:
  - the real job shows with its status, match score and revision count;
  - `?` opens the cheat sheet, and `?`, Esc or a backdrop click closes it;
  - `r` refetches, but not while the dialog is open or while typing in an input;
  - with `/jobs` intercepted to return `analyzing`, the page polled 3 times in 5 s, then stopped once the status changed;
  - no console errors or hydration warnings. `pnpm typecheck` and `pnpm lint` pass.

### Day 12: Job queue view (done, 2026-11-15)
- Dense table with columns: status, match score, title, company, location, fetched date, revision count.
- Filter by status and date, sortable columns, row count in the header.
- Keyboard:
  - `j`/`k` move between rows, `Enter` opens the job, `t` tailors it, `x` rejects it;
  - `n` opens a dialog for pasting a new job.
- Rows in `analyzing` poll until they change, and failed rows show the error on hover.
- **Done when:** you can triage a day's jobs without touching the mouse.
- Done:
  - **The queue** (`components/queue/`) has the columns above. Match, Company and Fetched sort by clicking the header (click again to flip). Filters are status chips, a fetched date and a title/company search (`/`).
  - **Filters and sort live in the URL**, so a filtered view survives a reload and Back from a job.
  - **Keys:** `j`/`k` (or arrows), `Enter`, `t`, `x`, `n`, `/` and `r`. `x` on a rejected job restores it to the queue, so a mistaken reject is one key to undo. `t` on a job already in review points you to the review screen instead of silently re-tailoring.
  - **`n`** opens a form for title, company, location, URL and description, submitted with `⌘/Ctrl+Enter`. "Tailor right away" is on by default. A known posting URL shows "Already in the queue".
  - Failed rows show their error on hover. The list polls while any row is `analyzing`.
  - **Fixed:** a dialog now focuses the field marked `data-autofocus` (React's `autoFocus` loses to `showModal()`). Plain Enter/Space on a focused button is left to the button. Header and filter buttons don't take focus on click, so shortcuts keep working after mouse use.
- Verified keyboard-only in headless Chromium on throwaway jobs, deleted afterwards:
  - added 3 jobs with `n`; a duplicate URL was recognised;
  - searched with `/`; moved with `j`/`k` (clamped at the ends);
  - rejected and restored with `x`; filtered by status through the URL;
  - tailored with `t` and watched the row go `analyzing` → `in review` (match 85) through polling;
  - sorted by clicking a header, then opened a job with `Enter`; Back kept the filters;
  - saw a failed row's error on hover; the cheat sheet lists every queue key; no console errors.
  - Lesson: an early run, before the focus fix, typed into the queue instead of the dialog and re-tailored the real job twice (r3, r4). Kept: r4 (match 85) is now its current draft. Browser tests must now start on a view filtered to their own throwaway rows.

### Day 13: Split-screen review (done, 2026-11-15)
- Left pane: the job description, with matched keywords highlighted and missing ones marked.
- Right pane: draft sections. Each bullet can be expanded to show the master-CV highlights it cites (`source_ids`), so claims can be checked side by side.
- Header: match score, missing-keywords list, revision number and model.
- Both panes scroll independently, and `[`/`]` move to the previous or next job in the queue.
- **Done when:** the full draft and its evidence can be reviewed on one screen.
- Done:
  - **`/jobs/{id}`** (`components/review/`) shows the posting on the left and the draft on the right. Each pane scrolls on its own.
  - **Keywords:** matched ones are underlined green in the posting and in the draft, and missing ones are dashed red (`lib/highlight.ts`: whole-word, case-insensitive, longest first). The legend counts both, and matched keywords that the posting words differently are listed under it.
  - **Evidence:** each bullet opens (click, or `e` for all) to show the master-CV highlights it cites, with their text, metrics and the keywords used. A citation that isn't in the CV version the draft came from is flagged red. The CV is fetched by the draft's `master_cv_id`, so old drafts show the facts they were made from.
  - **Header:** position in the queue, job status, match score, a revision picker (`?rev=N`; the newest by default), draft status, model (the prompt version on hover), the failure reason if any, missing-keyword chips, and the fact/style checks in a collapsible list.
  - **Keys:** `[`/`]` previous/next job in the queue you came from (same filters and sort, remembered per tab), `e` evidence, `Esc`/`u` back to that queue, `t` tailor a queued or failed job.
  - **Fixed:** the review screen briefly used the default queue until the remembered one loaded, so a fast `]` could go nowhere. It now waits for the right queue.
- Verified in headless Chromium:
  - read-only on the real job (GET requests only): r4–r1 in the picker, match 85, 4 missing keywords;
  - 13 matched and 3 missing marks in the posting; 3 sections and 13 bullets in the draft;
  - `e` opened all 13 evidence panels, 0 broken citations; picking r2 showed match 78 and "superseded";
  - the draft pane scrolled while the posting and the window stayed put;
  - on 3 throwaway jobs (deleted afterwards), opened from a filtered queue: `]` `]` reached 3 / 3, a third `]` said "Last job in the queue.", `[` `[` returned to 1 / 3, and `Esc` returned to the same filtered queue; no console errors.

### Day 14: Review actions (done, 2026-11-15)
- Inline bullet editing with debounced autosave through `PATCH /drafts/{id}/content`. Bullets can be added, removed and reordered.
- **Regenerate** (`r`) takes an optional instruction ("lean harder on Kafka") and shows a revision switcher with a diff against the previous revision.
- **Approve** (`⌘/Ctrl+Enter`) renders the PDF, then **Download** (`d`).
- Tabs: Bullets / Cover letter (editable) / PDF preview (iframe).
- **Done when:** the whole flow, from new job to approved PDF, is possible from the dashboard.
- Done:
  - **Editing** (`i`, `Esc` when done): the summary, every bullet, its citations (remove one, or "+ cite…" another highlight of the same role), and the emphasised skills. In a bullet, `Enter` splits it, `Backspace` in an empty one removes it, and `Alt+↑/↓` moves it.
  - **Autosave:** edits show at once and save 0.8 s after you stop typing (`useDraftEditor`). Saves run one at a time, and the toolbar shows Saved / Unsaved / Saving / the error. Anything that reads the saved copy (approve, preview, downloads, leaving the page) saves first. Closing the tab with unsaved edits asks first.
  - **Only the current draft of a job in review is editable.** Superseded and approved revisions, and a job that is generating, say why instead.
  - **Regenerate** (`r`) asks for an optional instruction. When the new revision arrives it opens with the diff, which shows the instruction and the match score change.
  - **Compare** (`c`) diffs a revision with the one before it (`lib/diff.ts`): the summary, bullets per role, skills and cover letter. A lightly reworded bullet is marked word by word; one that was mostly rewritten shows as the old line struck out over the new one.
  - **Approve** (`⌘/Ctrl+Enter`, also from inside a field) asks for confirmation when there are fact warnings, then renders the PDF and opens the PDF tab. **Download** (`d`) saves it; before approval it says how to get one.
  - **Tabs** `1` Bullets, `2` Cover letter (editable, word count, `.txt` download), `3` PDF: the approved PDF, or before that the HTML preview scaled to the pane, reloaded after each save.
  - **Fixed:** key hints on primary buttons were white on white (`Kbd inverse`).
- Verified in headless Chromium on throwaway jobs (deleted afterwards, with their PDFs):
  - keyboard-only from the dashboard: added a job with `n`, it tailored, opened it, edited and split bullets, approved through the fact-warning prompt, downloaded the PDF (`%PDF`), and the queue showed it approved;
  - autosave reached the server (the revision list then said "edited"); split, Backspace-remove, Alt+↑ and "+ cite…" all saved;
  - the cover letter edit saved and its `.txt` downloaded; the preview showed the edit;
  - `r` with an instruction made r2 and opened its diff by itself in about 6 s; r1 was then read-only; `d` before approval and `i` after it explained themselves;
  - the only writes were to the throwaway jobs; no console errors. The real job was not touched (r4 is still its draft).

### Day 15: End-to-end pass and polish (done 2026-11-16)
- Run one real day of jobs through the full flow and fix the slowest points.
- Empty, loading and error states for every view.
- Playwright smoke test of the main flow: add job → tailor → edit → approve → download.
- Production compose profile (`next build` + `next start`, uvicorn without `--reload`) and a README update.
- **Week 3 exit:** you can go from a pasted job to a reviewed, downloaded, ATS-safe PDF in a few minutes, mostly from the keyboard.
- Done:
  - **States, queue:** loading; an empty queue (with New job); no matches (with Clear filters); the API unreachable ("Can't reach the API at …", with Retry); and a warning when there's no active CV, so you see it before a tailor fails.
  - **States, review:** loading; job not found (also for a malformed id) with a way back; the API unreachable; a draft that fails to load; a missing CV version (the draft still shows, without evidence); a preview or PDF that fails to render (the reason, not raw JSON); a failed approve, explained next to the draft, with nothing locked.
  - **Also:** a shared `StatePanel` component; `app/not-found.tsx` and `app/error.tsx`; no retries on 4xx; approve errors are shown inline instead of as a toast.
  - **Playwright** (`frontend/e2e`, `pnpm e2e`):
    - `states.spec.ts`: 15 state tests against a mocked API (no data, no LLM, no writes).
    - `smoke.spec.ts`: the real flow, add → tailor → edit → approve → download, from the keyboard. It uses one real Groq call on purpose, works on a throwaway job and deletes it afterwards.
  - **Production:** `docker-compose.prod.yml` (uvicorn without `--reload`; `next build` + `next start`). `frontend/Dockerfile` now has `dev` and `prod` targets. The prod images get their own tags, and the CV file is kept out of images. `next.config.ts` became `.mjs`, so `next start` doesn't need TypeScript: before, it installed TypeScript over the network at startup and took 44 s to be ready.
- Verified:
  - `states` 14/14 and `smoke` 1/1 in Chromium. The smoke run took 43 s, and tailoring took 4.6 s (1 attempt, about 5.1k tokens). Afterwards the ZZ job and its PDF were gone, and the real job and its 4 drafts were byte-for-byte unchanged (r4 is still the draft).
  - The prod images build, including `next build` with lint and types. `next start` was ready in 1.5 s. The prod API, run on :8001, was healthy against the real DB, ran without a reloader process, and had no CV file in its image.
  - **Real run-through (2026-11-16):** real remote postings, from paste to approved PDF. Two problems came up and were fixed:
    - **Duplicate posting links.** Adding a second job with the same posting URL looked like a title clash and lost what had been pasted. Jobs are matched by URL, so a shared link (e.g. a Glassdoor recruiter "matches" page) made a new role look like an existing one. New job now stays open, keeps the pasted text, says the URL is the reason, and links to the existing job (state test 15).
    - **Repair call over the tokens/min limit.** Any draft that needed its one repair call failed on the free tier ("Prompt is too large for the 8000 tokens/min limit"), even for a normal-sized posting. The repair resent the CV, the posting and the whole first answer (about 6.2k tokens). It now leaves the posting out and keeps the CV and the allowed lists, so the checks still hold (about 4.4k tokens). Pressing `t` on the failed job then worked.
- Verified: after both fixes, `states` 15/15 and backend tests 160 passed (1 skipped). The run-through jobs were tailored, edited and approved, and their PDFs downloaded.
- Follow-up (backlog): there is no form to edit a job's title, company or description after adding it (the API supports it until approval). For now, steer the output with `r` plus an instruction, or edit the draft with `i`.

---

## Week 4: Automatic Job Ingestion (Phase 4)

Goal: the queue fills itself every morning with fresh, deduplicated, relevant jobs, so no board has to be visited by hand. Two searches:
- **Remote roles from any country or company**, as long as someone living in Kenya can take them (worldwide, Africa, EMEA, or a timezone that overlaps UTC+3). Remote roles open only to US or EU residents are filtered out.
- **On-site or hybrid roles in Kenya.**

Rules for every source:
- Official APIs, public feeds and your own alert emails only. No scraping LinkedIn or Indeed: their terms forbid it, and accounts get blocked.
- Each source's terms, rate limits and country coverage change, so check them again on the day the source is built.
- Search preferences are personal, like the CV: `backend/data/search.json` is gitignored, and a `search.example.json` is committed.

### Day 16: Ingestion foundation
- **Source adapters:** one interface, `fetch() -> list[RawPosting]`. Each posting is normalised to a `JobCreate`, and its HTML description goes through the existing `jd_clean`.
- **New job fields:** `external_id`, `posted_at`, `employment_type`, `remote_scope` (`worldwide | region | country | onsite`), and `ingest_meta` (source, search, raw location text).
- **Duplicates across sources:** the same role on two boards is caught by company plus normalised title within 30 days, in addition to the existing `source_url` check.
- **`ingest_runs` table:** one row per source per run, counting fetched, new, duplicate, filtered and errors.
- **Scheduling:** a `worker` compose service runs every source on a schedule (default 06:00 EAT plus every 6 h). `POST /ingest/run` triggers a run now, and `python -m scripts.ingest [--source X] [--dry-run]` runs it by hand.
- **Done when:** a fake source in tests ingests, drops duplicates and logs its run, and a dry run prints what would be added without writing.
- Done (2026-11-17):
  - **Package** `backend/app/ingest/`: `RawPosting` and the `Source` interface, a source registry, the runner (claim, then process, as with tailoring) and the schedule. A `sample` source reads four fictional postings from `data/ingest_sample.json`.
  - **Migration** `c3d81f5e6a42`: the new job columns plus `dedupe_key` (backfilled for existing jobs), a unique (source, external_id), and the `ingest_runs` table.
  - **Duplicates:** URL, then source id, then company + title within 30 days. This also catches jobs added by hand and the same role listed twice in one fetch.
  - **Runs:** a failing source is retried once, recorded with its error, and never stops the others. One run at a time (an advisory lock); a run unfinished for 30 min is marked interrupted.
  - **Entry points:** `python -m scripts.ingest` (`--source`, `--dry-run`, `--list`, `--loop`), `GET /ingest/sources`, `GET /ingest/runs`, `POST /ingest/run` (202 / 409 / 422), and a `worker` service in both compose files.
  - The DB was backed up to `backups/` (gitignored) before the migration.
- Verified:
  - 174 backend tests passed (1 skipped), 13 of them new in `test_ingest.py`. `alembic check` is clean, the frontend typecheck and lint pass, and `openapi.json` is current.
  - On the real DB: a dry run of `sample` showed 2 would be new, 1 duplicate and 1 filtered, and wrote nothing. Two runs through the API gave 2 new, then 0 new and 3 duplicates. The sample jobs and runs were then deleted, leaving the 4 real jobs untouched.
  - The worker starts, logs its run times (00, 06, 12, 18 EAT) and idles while `INGEST_SOURCES` is empty.

### Day 17: Remote sources
- **Remote job boards:**
  - Remotive, RemoteOK and Arbeitnow (public JSON APIs);
  - We Work Remotely and Working Nomads (RSS);
  - Hacker News "Who is hiring" through the Algolia API, for the monthly thread.
- **JobIndex** (`https://jobindex.space/api/v1/mcp`), checked 2026-11-16:
  - an MCP server (JSON-RPC over HTTP) that combines company career pages and job boards (about 5.5M open jobs, 78 ATS platforms) and removes duplicates; search needs no account;
  - useful filters: `remote`, `applicant_country=KE` (remote roles that say Kenya-based applicants can apply), `location` (e.g. Nairobi), `employment_type`, `seen_within` (days);
  - one adapter covers many company boards, so `companies.json` only needs companies JobIndex misses;
  - its `remote` label includes US-only roles, so Apta's own eligibility check still runs. Search sometimes timed out, so the adapter retries and a failed run doesn't stop the other sources;
  - terms: searching through the MCP is free, but the API terms say automated use needs a plan ($19/month). Keep it to a few searches a day, and if it becomes the main source, take the plan or ask them.
- **Company boards:**
  - Greenhouse, Lever, Ashby and Workable job boards, read from their public JSON feeds.
  - The companies to watch live in `backend/data/companies.json` (gitignored; an example is committed). Grow the list whenever a good company turns up.
- **Remote eligibility from the posting text:**
  - "anywhere", "worldwide", "Africa", "EMEA" or a UTC±3 range mean eligible;
  - "US only", "must reside in", "EU work permit" or a US-states list mean not eligible;
  - unclear wording is marked `unknown`, not dropped.
- Every adapter is tested against a recorded response in `tests/fixtures/ingest/`, so tests never use the network.
- **Done when:** one real run brings in remote jobs from every source, and each is tagged with its remote scope.
- Done (2026-11-17):
  - **Adapters** in `app/ingest/sources/`:
    - `boards.py`: Remotive, RemoteOK (mojibake fixed), Arbeitnow, We Work Remotely (4 RSS feeds), Working Nomads;
    - `hn.py`: the newest "Who is hiring?" thread; each comment's `Company | Role | Location` header is parsed, and closed or deleted posts are skipped;
    - `jobindex.py`: `search_jobs` per `INGEST_SEARCH_TERMS` entry with `applicant_country=KE`, newest first. The same role reposted under other ids is dropped. `get_job` fetches the full description only for postings about to be added (at most `JOBINDEX_MAX_DETAILS`);
    - `companies.py`: Greenhouse, Lever, Ashby, Workable from `data/companies.json` (gitignored; `companies.example.json` committed). One company failing doesn't stop the rest.
  - **Eligibility** (`app/ingest/remote.py`): scope plus eligible true / false / unknown, with the reason stored in `ingest_meta.remote_why`. Postings not open to Kenya are filtered with that reason, and unclear ones are kept as `unknown`.
  - **Runner:** a title-keyword filter (`INGEST_TITLE_KEYWORDS`), an optional `enrich` hook (never in dry runs; a failure keeps the listing), and `min_hours_between_runs` for scheduled runs (Remotive 6 h, HN 12 h, JobIndex 24 h).
  - **CLI:** `--all` lists filtered postings. Otherwise they are summarised by reason, and repeated lines are collapsed.
  - The company list is left open for now, as agreed: it is tested on fixtures, and real companies are tried at the end of the week.
- Verified:
  - 227 backend tests passed (1 skipped). New: `test_remote.py` (32, on real location strings), `test_sources.py` (16, every adapter on recorded responses, no network), and 5 runner tests in `test_ingest.py`. `openapi.json` is unchanged.
  - Live dry run on the real DB, nothing written: Remotive 3 would be new of 17, RemoteOK 20/97, We Work Remotely 54/163, Working Nomads 15/35, Arbeitnow 3/300, HN 18/219, JobIndex 12/12, Greenhouse 0 (no companies listed yet). All 125 were tagged: 59 worldwide, 22 region, 8 country, 2 on-site, 34 unknown.
  - JobIndex `enrich` checked live: a 219-character blurb became a 4,059-character description.
  - Real inserts were checked as a dry run only, so the queue isn't flooded before Day 19 scoring. Turning sources on in `INGEST_SOURCES` is left for the end-of-week test.

### Day 18: Kenya on-site sources and job alert emails
- **Jooble dropped:** getting an API key needs a US phone number. JobIndex already covers Kenyan boards, so its Kenya on-site search takes Jooble's place.
- **Careerjet skipped:** it needs a publisher account with a key per website, and every call must pass the end user's IP and user agent. That's a poor fit for a scheduled worker, and JobIndex covers the same boards.
- **JobIndex Kenya search:** the same API as Day 17, searched with `location=Kenya` instead of `applicant_country=KE`.
- **Job alert emails:**
  - Set up alerts on LinkedIn, Glassdoor, BrighterMonday, Fuzu and MyJobMag. LinkedIn alerts arrive by email, so this is also how LinkedIn jobs get in, without scraping LinkedIn. Apta reads them from a dedicated Gmail label over IMAP with an app password (`ALERTS_IMAP_*`).
  - Only new mail under the label is read, and processed messages are remembered.
  - It extracts each job's title, company, location and link, with one parser per sender, tested on scrubbed fixtures.
  - Where the board allows it, the posting page is fetched for the description. Otherwise the job is queued with the alert's short text and flagged "needs description", and pasting the description fills it in.
- **Kenya location matching:** Nairobi, Mombasa, Kisumu, "Kenya" and hybrid. On-site roles outside Kenya are dropped.
- **Done when:** a day's alert emails and the Kenya search land in the queue with no manual copying, and none are duplicated.
- Done (2026-11-18):
  - **`jobindex_kenya`** (`app/ingest/sources/jobindex.py`):
    - searches each `INGEST_SEARCH_TERMS` entry with `location=Kenya`;
    - the work mode becomes the location ("Hybrid, Nairobi") and `ingest_meta.work_mode`, so the eligibility check reads it as on-site, hybrid or remote from Kenya;
    - checked live: 3,646 jobs in Kenya in 30 days, but only 78 on-site and 47 hybrid, so the search sends no work-mode filter;
    - both JobIndex sources now retry a failed search once ("Please retry" errors were common).
  - **`alerts` source** (`app/ingest/alerts/`):
    - `mailbox.py`: IMAP, read-only (`EXAMINE`, `BODY.PEEK`), `SINCE` the last `ALERTS_LOOKBACK_DAYS`; only messages not yet processed are downloaded. Login errors never include the password.
    - `alert_emails` table: Message-ID, board, received time and posting count. It is written only on real runs, and stores nothing personal. Mail from a sender with no parser, or that a parser fails on, isn't recorded, so it is read again once a parser exists.
    - Parsers, picked by sender domain (forwarded alerts too): Glassdoor so far. Its jobs are stored under source `glassdoor` (the adapter goes in `ingest_meta.via`) with `needs_description`, since Glassdoor doesn't allow page fetches. For boards that allow it, `enrich` reads the page's JSON-LD `JobPosting` description (at most `ALERTS_MAX_DESCRIPTIONS` per run).
    - LinkedIn, BrighterMonday, Fuzu and MyJobMag parsers follow when their sample emails arrive.
    - Pasting a description over an ingested job clears `needs_description`.
  - **Duplicates:** the same title under a longer company name ("M-Kopa" / "M-KOPA Solar") now counts as the same role, both within one fetch and against the last `INGEST_DEDUPE_DAYS`.
- Verified:
  - 243 backend tests passed (1 skipped). New: `test_alerts.py` (Glassdoor parser on a scrubbed real alert, IMAP reader against a fake server, the whole runner without duplicates over three runs), the Kenya search and retry in `test_sources.py`, and the duplicate rule in `test_ingest.py`. `openapi.json` is unchanged.
  - Live dry runs, nothing written:
    - `jobindex_kenya`: 195 fetched, 63 would be new, all tagged on-site in Kenya or remote from Kenya.
    - `alerts` on the real mailbox: 15 Glassdoor emails, 153 postings, all parsed. All were filtered (147 not open to Kenya, 6 by title), because the current Glassdoor alerts are for US, Canada, Australian and German places. Nairobi or worldwide-remote alerts are needed.
    - 2 alert emails from jobindex.space have no parser and were left unread; JobIndex is already an API source.

### Day 19: Matching and filtering (no LLM)
- **Pre-filter score (0–100), from:**
  - how much of the posting's text overlaps your CV skills and keywords (weighted: required skills count more than nice-to-haves);
  - title match against target titles;
  - seniority fit;
  - freshness (posted within 14 days);
  - remote eligibility.
- **Hard filters in `search.json`:** blocked titles and keywords (e.g. "senior staff", a stack you don't use), companies to skip, oldest posting allowed, and employment type. Full-time, contract and part-time can each be on or off, since this may be a second role.
- **Outcome:**
  - Jobs at or above the threshold go to `queued`.
  - The rest are stored as `rejected` with the reasons in `ingest_meta`, so `x` brings one back if the filter was wrong, and the threshold can be tuned from real data.
- **Optional auto-tailor:** the top N new jobs (default 0, i.e. off) are tailored automatically each morning. The run stops before Groq's daily token limit.
- **Done when:** on a week of recorded postings, the filter keeps the jobs you would have picked. You check this against your own labels (aim: few good jobs dropped, under half of what is queued poor). No Groq call is spent on a filtered-out job.
- Done (2026-11-18):
  - **Score** (`app/ingest/scoring.py`), out of 100 with the weights in `search.json`:
    - skills 40: a tech vocabulary of about 100 terms (case-sensitive where the word is ambiguous: Go, REST, Spark). Terms under "nice to have" headings, or in "… is a plus" sentences, count half. With few terms the part leans towards 50, and jobs flagged `needs_description` get 50 ("not judged").
    - title 25: word overlap with `target_titles` (or the CV's job titles), treating engineer and developer alike. "Engineer" alone (a lubes or survey engineer) counts only as a related role, and support, sales, interviewer, trainer and similar titles get 10.
    - seniority 15: the level in the title against `levels`, and "N+ years" against your experience.
    - freshness 10 (full marks up to 3 days, falling to half at 14) and remote 10 (eligible, unclear or not open).
    - Each part's reason is kept, and shown as the "why".
  - **`search.json`** (gitignored; `data/search.example.json` committed): threshold, target titles, levels, years, blocked titles and keywords, companies to skip, oldest posting allowed, employment types, and extra or ignored skills. A missing file rejects nothing. A broken one fails the run instead of letting everything through.
  - **Runner:** hard filters run before enrich, so a filtered posting costs no page fetch. Every new job stores `prefilter_score`, with the parts in `ingest_meta.score`. Rejected jobs get `status=rejected` and `ingest_meta.rejected_because`. `ingest_runs.rejected` counts them, and a rejected posting that comes back is a duplicate, not a new job.
  - **Auto-tailor** (`app/ingest/auto_tailor.py`, `AUTO_TAILOR_TOP_N`, default 0): runs in the worker after each scheduled ingest. It takes up to N queued jobs per day, best score first, one at a time and a minute apart, and stops when the last 24 hours' draft tokens plus an estimate for the next job would pass `GROQ_DAILY_TOKEN_LIMIT`. It only looks at `queued` jobs, so rejected jobs never reach Groq.
  - **Labelling:** `scripts.ingest --save data/eval/postings` records what each run fetched. `scripts.score_check` rescores the recordings with the current settings, writes a labels CSV to fill in with y/n, and prints a threshold sweep: queued, good kept, good dropped, and the poor share.
  - The queue API can sort by `prefilter_score`. Migration `e4b19c7d2a58` adds `jobs.prefilter_score` and `ingest_runs.rejected`.
- Verified:
  - 283 backend tests passed (1 skipped). New: `test_scoring.py`. It covers the vocabulary, weighting, titles, levels, years, hard filters, the threshold and search-file errors, and checks that the runner stores rejected jobs with reasons, repost duplicates, restore with `x`, and skips enrich for filtered postings. It also tests auto-tailor: off by default, top N through the real pipeline with a fake LLM, and the stop at the token limit. `openapi.json` and the frontend types were regenerated; typecheck and lint are clean.
  - A live dry run on the remote sources and JobIndex, with the real CV, recorded 125 postings. With the threshold at 55, 73 would be queued. Close matches scored 60–80; DevOps, data and other neighbouring roles scored 50–60; support, sales and non-software engineering roles scored under 55.
  - Still open: the label check needs a week of `--save` recordings and your y/n labels, then a threshold from the sweep.

### Day 20: Dashboard and polish
- **Queue:** a Source column and filter; the pre-filter score next to the match score; a "why" tooltip with the reasons; and a "New since yesterday" view.
- **Review header:** where the job came from, its remote scope, and a link to the original posting.
- **Ingestion panel:** the last run per source (counts and errors), "Ingest now", and the filtered-out jobs from today, to check the filter.
- README section on sources, the preference files and how to add a company or a source.
- **Week 4 exit:** each morning the queue holds the day's relevant remote and Kenya roles with reasons, deduplicated across boards, and you never open a job board to find them. Postings you'd never apply for cost no Groq calls.
- Done (2026-11-18):
  - **API:** `GET /jobs` takes `source` (repeatable) and `new_within_hours`. Queue rows carry `prefilter_why` and `rejected_because` from `ingest_meta`. `GET /jobs/sources` lists the sources that have jobs, with counts.
  - **Queue:** Pre (pre-filter score, sortable, with the reasons on hover) and Source columns, a source filter, and a "new since yesterday" chip (`?new=1`, the last 24 hours). They live in the URL like the other filters.
  - **Review header:** the source (and the alert adapter it came through), remote scope, posting date, pre-filter score with its reasons, and a link to the original posting.
  - **Ingestion page** (`/ingest`, in the top nav): the last run per source (fetched, new, rejected, duplicate, dropped, errors, and the error text), "Ingest now" for the scheduled sources and Run for any one, with polling while a run is going. Below it, the jobs the pre-filter rejected in the last 24 hours, best score first, with their reasons and a Restore button.
  - **README:** the sources table now includes `jobindex_kenya` and `alerts`. New sections: pre-filter score, auto-tailor, dashboard, the preference files, labelling with `score_check`, and how to add a company or a source.
- Verified:
  - Backend: 286 passed (1 skipped). New tests in `test_jobs.py` cover the source and age filters, `/jobs/sources`, and the reasons on list and detail rows. `openapi.json` and the frontend types were regenerated; typecheck, lint and Prettier are clean.
  - Mocked Playwright (`e2e/states.spec.ts`, 18 passed). Three are new: the queue's score tooltip, source column, and source and "new" filters (checked in the URL and the API query); the review header's origin line and link; and the ingestion panel's run counts and error, "Ingest now", and Restore on a filtered job.
  - Still open:
    - The Week 4 exit check, over a few real mornings with `INGEST_SOURCES` set.
    - The end-of-week tests: real companies in `companies.json`, and sources turned on.

---

## Week 5: Mechanical feel, settings, and go live (Phase 5)

Goal: the interface feels like a machine at work, while keeping every button, shortcut and layout as it is. Everything Apta needs is configured from a Settings page, including the schedule and the reference resume, and Apta runs on real mornings.

### Day 21: Mechanical UI (done, 2026-11-18)
- Nothing moves: the same layout, buttons and shortcuts. Only how the interface shows that work is happening changes.
- **Activity everywhere:** a thin activity rail under the header while any request or job is in flight, and a status readout in the header (idle, syncing, tailoring, ingesting) with a live clock.
- **Instrument typography:** scores, counts, dates and IDs in tabular mono; column headers set like instrument labels.
- **Tactile controls:** buttons press in, the selected row's marker slides, and counts tick when they change.
- **Busy states:** a terminal-style spinner for loading and analyzing, and a scanning bar on a tailoring job and on a running ingest. Toasts carry a timestamp, like a log.
- `prefers-reduced-motion` turns the motion off. No new dependencies.
- Done (2026-11-18):
  - `SystemStatus.tsx`: the header readout (idle, sync N, writing, tailoring N, ingesting, fault) and a clock, read from the query cache with no requests of its own. `ActivityRail` runs along the header's bottom edge while anything is in flight.
  - `Spinner` (braille frames) replaces the pulsing dot in loading panels, the "Generating a new revision…" bar and a running source. `.apta-scan` sweeps the analyzing badge and running work; `.apta-tick` glows a number when it changes (match score, run counts, the queue count).
  - Column headers in uppercase mono; scores, counts and dates in mono. Buttons are raised keys that sink when pressed; the selected row's marker slides in. Toasts slide in with a timestamp.
  - All motion is in `globals.css` (transforms, overlays and colour only) and is off under `prefers-reduced-motion`.
  - Also: the posted date and an original-posting link on each line of the CLI report (`--no-links` to hide them), and Posted and ↗ columns in the queue and the rejected list.
- Verified: typecheck and lint clean; mocked Playwright 18 passed (one cold-compile timeout passed on rerun); screenshots checked in light and dark.

### Day 22: Settings store (backend) (done, 2026-11-20)
- **Where settings live:** a `settings` table holds what the Settings page edits. Each value is read as: the saved value, else `.env`, else the default. Every field can be reset to its default.
- **Editable groups:**
  - **Schedule:** sources on or off, first hour, every N hours, UTC offset.
  - **Ingestion:** maximum posting age, duplicate window, title keywords, search terms.
  - **Search preferences:** today's `search.json` (threshold, weights, hard filters, levels).
  - **Companies:** today's `companies.json` (ATS and slug per company).
  - **Auto-tailor:** top N per run, daily Groq token limit.
  - **Alert emails:** IMAP label, look-back days, descriptions fetched per run.
  - **Resume output:** page size, maximum pages, skill groups to omit.
- **Secrets stay in `.env`:** `GROQ_API_KEY` and the IMAP password are never sent to the browser or stored in the table. The page only shows whether each one is set, with a "Test connection" button for Groq and for IMAP.
- **API:** `GET /settings`, `PATCH /settings` (validated per group, with a clear error per field), `GET /settings/secrets` (set or not set), `POST /settings/test/groq`, `POST /settings/test/imap`.
- **No restarts:** the worker re-reads the schedule at least once a minute, so a change takes effect at the next slot. `GET /settings/schedule` returns the next few run times.
- **Migration:** on first start, the existing `search.json` and `companies.json` are imported into the table. The files stay as a fallback and an export format.
- Done (2026-11-20):
  - `settings` table (key → JSONB; migration `f5a2c8e1b937`). Keys are `group.field`, or `search` and `companies` for the two whole documents.
  - `get_settings()` is now the `.env` settings with the saved values laid over them in memory, so every existing caller sees them unchanged. `app/services/settings_store.py` refreshes that overlay at API start, after each PATCH, before each ingest run, and every minute in the worker. A failed refresh keeps the last values.
  - `GET /settings` returns `values`, `fallback` (what a reset gives), `source` per key (saved, env, file or default), `updated_at` and `warnings`. `PATCH /settings` saves only what's sent, `null` resets a field or a whole group, and a 422 names the field (`body.schedule.first_hour`). Source names are checked against the registry, and list items can't contain commas (`.env` keeps lists comma-separated).
  - Saved values are re-validated on each read. One that no longer fits (a removed source, for example) is ignored with a warning.
  - `GET /settings/secrets` reports set or not set only. `POST /settings/test/groq` looks the model up (no tokens). `POST /settings/test/imap` logs in and opens the label read-only. Both strip the secret from any error text.
  - `GET /settings/schedule?n=6`: the run hours and the next runs (empty when no source is on). `/ingest/sources` and `/ingest/run` use the saved sources.
  - Worker: re-reads the settings every minute and fires a slot only if it falls since the last check, so a schedule change never runs a slot from hours ago. It logs "settings changed" when the schedule does.
  - First start imported `search.json` (threshold 55). A `_imported.<name>` marker keeps a reset from importing it again. An invalid file isn't imported, and the import is retried once it's fixed.
- Verified: 311 passed, 1 skipped (25 new in `test_settings.py`). Live: the worker picked up a first-hour change within a minute, the reset restored it, the IMAP check connected, and the Groq check connected (one transient failure on the first try, then 3 of 3).

### Day 23: Settings page (done, 2026-11-20)
- `/settings` in the top nav, with sections on the left (Schedule, Sources, Search preferences, Companies, Auto-tailor, Alert emails, Resume output, Connections) and the form on the right. Same look, keys and density as the rest of the app.
- **Schedule:** the run hours as a clock strip, the next runs, and per-source toggles with each source's description and last-run counts.
- **Search preferences:** threshold and weights, with a live preview: how many of the last 7 days' ingested jobs would be queued at the new threshold.
- **Companies:** an editable table (company, ATS, slug), with a check that fetches the board once.
- Save with `mod+s`; a dirty-state marker and a guard before leaving unsaved changes; "reset to default" per field.
- Mocked Playwright tests for each section's save, validation error and reset.
- Done (2026-11-20):
  - `/settings` (`components/settings/`): one draft covers every section, so switching sections keeps edits. The section is in the URL hash. `j`/`k` move between sections and `mod+s` saves from anywhere, inputs included.
  - Save sends only what changed. A value set back to its fallback is sent as `null`, so it follows `.env` or the file again rather than being pinned. Each field shows where its value comes from (saved, .env, file, default) and a Reset when it differs from the fallback.
  - Bounds are checked in the browser first (they mirror the backend's), so a bad value never reaches the API. A 422 from the API lands on its field, and the section gets a "!" in the nav. Unsaved sections get a dot, and the header lists them; Discard drops them. Leaving the page (an in-app link or closing the tab) asks first.
  - Schedule: a 24-hour strip with the run hours in the schedule's time zone, the next four runs computed from the unsaved values, and the source table with on/off, description and last-run counts.
  - Search preferences: the threshold as a number and a slider. `POST /settings/search/preview` rescores the last 7 days of ingested jobs with the unsaved preferences (debounced 400 ms; threshold sent as 0). The page counts the scores at or above the threshold itself, so dragging the slider costs nothing. A strip shows every score against the threshold. Weights show their share of the score.
  - Companies: one table across the four platforms (platform, slug, name), with add, remove and Check. `POST /settings/companies/check` fetches the board once and offers the name the board gives.
  - Connections: which secrets are set, and Test buttons for Groq and the alerts mailbox.
  - The Ingestion page points at Settings instead of `INGEST_SOURCES` and `search.json`.
- Verified: backend 313 passed, 1 skipped (2 new). Mocked e2e: 14 new in `e2e/settings.spec.ts`, all passing; `states.spec.ts` 18 of 18 (three timed out on the first run while the dev server compiled, then passed). `mockApi` moved to `e2e/mock.ts` so both specs share it. Live and read-only: the page loads the real settings, and the preview rescored 47 jobs in about 2 s.

### Day 24: Reference resume (done, 2026-11-20)
- A Resume section in Settings for the master CV that every draft is tailored from.
- **Versions:** the list from `/cv/versions` (date, label, which is active, how many drafts used it), switching the active version, and a diff between any two.
- **Editing:** a structured form for contact, summary, experience, projects, skills and education. Saving creates a new version; old versions are never changed, so past drafts keep their evidence.
- **Import and export:** upload or download `master_cv.json`, and a rendered PDF preview of the master CV with the existing template.
- Personal details stay in the database and in gitignored files only. Tests use the "ZZ" fixture CV.
- Done (2026-11-20):
  - Settings → Master CV (`components/settings/cv/`). It stays mounted while you switch sections, so an unsaved edit survives; the nav shows a dot for it, the leave guard covers it, and `mod+s` saves it while that section is open.
  - Versions: version, label, saved date, how many drafts used it, Active or "Make active", and per row Preview, Edit and JSON. `GET /cv/versions` now returns `drafts` per version (one grouped count).
  - Compare: tick any two versions. The diff (`cv/diff.ts`) matches list items by id (or category, label, name, institution), not by position, so adding a role at the top is one "added" line. String lists (tech, keywords, details) show what was removed and added. It always reads older → newer.
  - Preview: `GET /cv/{id}/preview` renders the whole CV (every role, project and highlight, untailored, via `render.master_content`) with the resume template and the same fit-to-page; `GET /cv/{id}/pdf` renders a PDF on request without storing it (Open, or Download with `?download=true`). The draft preview component (`ScaledPreview`) is shared.
  - Edit: a form for contact and links, summary, experience, projects, skills and education, with add, remove and move for every list. New roles, projects and highlights get an unused id (`exp-acme-h3`). Metrics are kept as they are. Ids, YYYY-MM dates, URLs and required fields are checked in the browser first; a 422 lands on its field, or above the form for a whole-CV error (e.g. a duplicate id). "Preview edits" renders the unsaved body through `POST /cv/preview`. Save posts a new version (with a label, and active or not); the version it started from never changes.
  - Import reads `master_cv.json` (or a saved version's `{data: …}`), fills in missing lists, and opens it in the editor with a list of its changes against the active version. Nothing is saved until you press Save. Export downloads a version's body as `master_cv.json`, the format `scripts.seed_cv` reads.
- Verified: backend 317 passed, 1 skipped (4 new in `test_cv.py`: draft counts, `master_content`, preview and PDF of a version, preview of an unsaved body). Mocked e2e: 6 new in `e2e/cv.spec.ts`, all passing; `settings.spec.ts` 14 of 14 (one timed out on the first run while the dev server compiled, then passed); `states.spec.ts` 18 of 18. Live and read-only: `/cv/versions` lists the real version with its 9 drafts, and its preview (2 pages) and PDF (1.5 s) render.

### Day 25: Go live (from the Settings page) (done, 2026-12-02)
- Turn the sources on and add real companies, from Settings.
- Replace the Glassdoor alerts with Nairobi and worldwide-remote ones. Set up LinkedIn, BrighterMonday, Fuzu and MyJobMag alerts.
- Daily `--save data/eval/postings` recordings start, for Day 28.
- Parsers for each new alert sender once its sample email arrives (scrubbed fixtures, as for Glassdoor).
- **Week 5 exit:** every setting the app needs is changed from the browser, except the two secrets, and the queue fills on schedule.
- Done so far (2026-11-20):
  - The daily recordings are a setting, not a cron job: Settings → Schedule → "Record postings" (`INGEST_RECORD_POSTINGS`, off by default). When it's on, the worker appends each scheduled run's new and rejected postings to `data/eval/postings/<date>.jsonl`, the same file `--save` writes. A failed write is logged and doesn't stop the worker.
  - Dry run of every free source (nothing written): arbeitnow 6 new, hn_hiring 0, jobindex 1, jobindex_kenya 40, remoteok 8, remotive 1, weworkremotely 25, workingnomads 5, alerts (Glassdoor) 2. No fetch errors.
  - Settings (2026-11-20 to 22): 19 companies saved (Greenhouse 9, Lever 1, Ashby 9, Workable none), `sample` off and "Record postings" on. On 22 Nov the schedule became alerts, ashby, greenhouse, hn_hiring, jobindex, jobindex_kenya, lever, remoteok, remotive, weworkremotely and workingnomads (workable dropped: no board yet). The stack was down from 20 Nov until 22 Nov, so no runs happened in between.
  - First scheduled run with every source (22 Nov, 12:00): 147 new jobs (greenhouse 33, jobindex_kenya 32, weworkremotely 50, ashby 18, workingnomads 7, alerts 3, remoteok 3, jobindex 1), 0 fetch errors, recorded to `data/eval/postings/2026-11-22.jsonl`. The worker picked up the new sources without a restart.
  - Hosting (2026-11-30): the stack was found down again (containers removed, volumes intact), so nothing ran from 22 Nov until it was restarted on 30 Nov. To stop depending on this machine, Apta moves to a server reached over Tailscale (`docs/HOSTING.md`, `deploy/deploy.sh`). Oracle Always Free rejected a prepaid card, so it's an AWS EC2 t4g.small (Ireland, Arm) on Free plan credits, which end by about 1 Jun 2027. Compose ports are now published on 127.0.0.1 only. The prod worker's `data/eval` mount is writable; it had been read-only, so recordings would have failed there.
  - Deployed 2026-12-01 to https://apta.taild1646a.ts.net. The laptop stack had stopped again when it shut down (30 Nov), so the first deploy failed on an empty dump; the script now starts the local database itself. After the second deploy, the server matched the laptop: 610 jobs, 0 applications, 208 alert emails, 4 PDFs, and all three recordings. The Queue, Applications and Settings pages return 200 over HTTPS, CORS allows the web origin, the bundle points at the `:8443` API, and the worker can write recordings. The local worker is stopped.
  - Exit check (2026-12-02): three clean scheduled runs in a row on the server, 1 Dec 18:00, 2 Dec 00:00 and 06:00 (UTC+3). Each had 0 fetch errors and was recorded to `data/eval/postings/`, with 22, 9 and 6 new jobs. hn_hiring and jobindex skip runs inside their 12 h and 24 h minimum gaps, as designed. Settings were already all in the browser (Days 22–24), so the Week 5 exit is met.
  - Alert senders without a parser moved to the Backlog. The 18:00 run left 33 emails unread: jobindex.space 15, google.com 14, FlexJobs 3, Wellfound 1.
- Verified so far: backend 319 passed, 1 skipped (2 new in `test_settings.py`). Mocked e2e: `settings.spec.ts` 14 of 14 (the schedule test now ticks "Record postings"), `cv.spec.ts` 6 of 6. Lint and typecheck clean. The restarted worker started cleanly.

---

## Week 6: Applications and tuning (Phase 6)

Goal: a job's story continues after you approve it, and the pre-filter is tuned against your own picks from a week of real mornings.

### Day 26: Application tracking (backend) (done, 2026-11-22)
- Statuses after `approved`: `applied → interviewing → offer | rejected | withdrawn`, each change dated.
- Per application: when and where you applied, and which draft revision or PDF was sent (pinned, so later revisions don't change it).
- Notes and follow-up dates.
- `GET /applications` with status and date filters; counts by status.
- Done (2026-11-22):
  - `applications` (one per job) and `application_events` (one per status change, dated), migration `a6d3f0c2e815`. Applying needs the job `approved`. The job keeps that status, and the application carries the story from there.
  - Pinned: applying copies the approved draft's PDF to `{job_id}/applied-r{N}.pdf` and stores the draft id, revision, SHA-256 and filename. `GET /applications/{id}/pdf` serves that copy and never re-renders it (410 if missing), so a later template change can't alter what was sent.
  - Status changes: `POST /applications/{id}/status` with an optional `at` (not in the future, not before the previous change) and a note. `rejected` and `withdrawn` are final and clear the follow-up. Mistakes are undone with `DELETE /applications/{id}/status/last`, not by moving backwards. `next_statuses` and `can_undo` in each response are there for Day 27's keyboard actions.
  - `GET /applications`: filters `status`, `q`, `applied_from`/`applied_to` (local days) and `follow_up_due`; sorts; and `counts` per status plus follow-ups due, over every filter except `status`, so the chips keep their numbers. Also `GET /jobs/{id}/application`, `PATCH` and `DELETE /applications/{id}`.
- Verified: backend 332 passed, 1 skipped (13 new in `test_applications.py`, one through a real approve and WeasyPrint). Live database migrated, and `GET /applications` answers with empty counts. Types regenerated; lint and typecheck clean.

### Day 27: Application tracking (dashboard) (done, 2026-11-22)
- An Applications view next to Queue, Ingestion and Settings: one row per application, status chips, and follow-ups due.
- Status changes and notes from the keyboard, as in the queue.
- The review screen shows the application once a job is applied for.
- Done:
  - `/applications`: status chips with counts, a "follow-ups due" chip, applied from/to dates and search, all in the URL. The table shows status, title (↗ to where you applied, or the posting), company, channel, applied, last change, follow-up (marked when due) and the revision sent. A side panel shows the selected application: the pinned PDF (view or download), status buttons, follow-up date, notes (saved when you leave the field) and the dated history.
  - Keys: `j`/`k` move, Enter opens the job, `i` interviewing, `o` offer, `x` rejected, `w` withdrawn, `z` undoes the last change, `n` notes, `f` follow-up, `/` search, `r` refresh. The toast after a change says `z` undoes it.
  - Review screen: an approved job gets a bar under the header. Before you apply it says so, and `a` opens "Record application" (channel, URL prefilled from the posting, applied on, follow-up, notes). Afterwards it shows the status, when and where you applied, the revision sent, the follow-up and a link to the Applications view.
- Verified: typecheck and lint clean. Browser tests (mocked API): the 3 new ones in `e2e/applications.spec.ts` and the 18 in `states.spec.ts` pass.

### Day 28: Tuning and exit checks
- Label the recorded postings with `scripts.score_check` and pick the threshold from the sweep (aim: few good jobs dropped, under half of what is queued poor). Save it from Settings.
- **Week 4 exit check** over the real mornings: the queue holds the day's relevant roles, deduplicated, and no job board was opened.
- **Week 6 exit:** a job goes from posting to applied and on to an outcome entirely in Apta.

---

## Week 7: Accounts and several users (Phase 7)

Goal: Apta can run other people's job searches next to yours, each person seeing only their own. Since Day 29 it has a login, and since Day 30 each user has their own data. Since Day 31 the worker runs every user on their own schedule, with their own Groq key and mailbox.

### Day 29: Accounts and sign-in (done, 2026-12-02)
- `users` table and sign-in that suits non-technical people: Google sign-in, or a one-time code sent by email. No passwords to manage.
- Invite-only. You (the admin) invite people by email; there's no public sign-up.
- Session in an httpOnly cookie. Every API route requires a signed-in user; `/health` stays open.
- **Done when:** signed out, every API route returns 401 and the web app shows the sign-in page; an invited test user can sign in and out.
- Done:
  - Google sign-in (OAuth authorization code flow) handled by the API, with no new packages: `/auth/google/login` sends the browser to Google with a random `state` (also in a 10-minute cookie, against login CSRF); `/auth/google/callback` swaps the code for the account's email, refuses it unless Google says it's verified, and signs in only emails in `users`. Then `GET /auth/me` and `POST /auth/logout`.
  - Tables `users` (the invite list, `is_admin`, `last_login_at`) and `user_sessions`. The cookie (`apta_session`: httpOnly, SameSite=Lax, Secure on https, 30 days) holds a random token; only its SHA-256 is stored, so a database copy holds no usable sessions.
  - Every router but `/health` and `/auth/*` needs a session (401). `ADMIN_EMAIL` is made an admin at startup. Admins invite with `POST /auth/users`, list with `GET`, remove with `DELETE /auth/users/{id}`, which ends that person's sessions.
  - Web: `/signin` with a "Sign in with Google" button and the reason for a failed attempt; any 401 goes there. The header shows who is signed in and a Sign out button. Every call sends the cookie (`credentials: "include"`).
  - Setup and invites: [HOSTING.md](HOSTING.md), "Sign-in".
- Verified: 18 new backend tests (`tests/test_auth.py`, Google faked), including one that fails if a router is added without the sign-in check. The test client now signs in for real, so the other tests go through it too; 343 pass. Browser tests (mocked API): 3 new in `e2e/auth.spec.ts`, and the other 44 pass. By hand: Google sign-in, refused before being invited, then in as admin, sign out and back in, locally and on the server.

### Day 30: Each user's own data (done, 2026-12-02)
- `user_id` on CVs, jobs, drafts, applications, settings, alert emails and ingest runs. A migration gives all existing data to you.
- Every query filters by the signed-in user. PDFs are stored per user.
- Tests that user B gets 404 for user A's jobs, drafts, applications, CVs and PDFs, including by guessing ids.
- **Done when:** two test users each see only their own data on every page.
- Done:
  - `user_id` (deleted with the user) on the seven tables. The migration gives existing rows to the admin (`ADMIN_EMAIL`, else the first admin), and makes the old global uniques per user: a job URL, a CV version, the active CV, a saved setting and an alert email.
  - The filter can't be forgotten: `app/db/owner.py` hooks the SQLAlchemy session. The sign-in check makes the request's session the user's; from then on every ORM query on an owned table, including `session.get` by id, counts and joins, gets `user_id = <you>`, and every insert gets your `user_id`. A session with no owner raises instead of returning everyone's rows; only startup recovery and removing a user use an explicit all-users session.
  - Settings are per user: each request loads the signed-in user's saved values for that request only (a ContextVar). `search.json` and `companies.json` are the admin's fallback; other users start from empty defaults. Background work (tailoring, Ingest now) gets sessions owned by the user who started it. Advisory locks (CV versions, ingest claims) are per user, so one user's run never blocks another's.
  - PDFs go to `storage/pdfs/{user_id}/{job_id}/`. PDFs made before keep their stored paths and still download.
  - Removing a user (`DELETE /auth/users/{id}`) now deletes everything of theirs, PDFs included.
  - Scripts and the worker act as one user: `APTA_USER`, else `ADMIN_EMAIL` (Day 31 runs the worker for everyone).
- Verified: 5 new tests in `tests/test_owner.py`: user B gets 404 for user A's job, drafts, application, CV and every PDF by id, and can't change or delete them; both users can add the same posting and each gets CV v1; saved settings don't cross; a session without an owner raises; removing B removes B's rows and PDFs. All 369 backend tests pass (in the api container, with WeasyPrint). The migration on the local database gave all 610 jobs, 14 drafts, 208 alert emails and 28 runs to the admin; `alembic check` finds no drift.

### Day 31: Each user's ingestion and secrets (done, 2026-12-02)
- The worker runs each user's sources and search preferences, deduplicating per user.
- Groq: each user adds their own free key, or uses a shared key with a per-user daily token budget.
- Alert inbox (IMAP) settings per user, with the password encrypted at rest (key from `.env`). Secrets are never sent back to the browser.
- **Done when:** two users each get their own queue on schedule, and one user's Groq or IMAP failure doesn't stop the other's run.
- Done:
  - The worker (`app/ingest/worker.py`) gives every user their own loop: once a minute it reads that user's settings, and when one of their slots comes it runs their sources and auto-tailors with their key. Users invited later get a loop within a minute; removed ones lose it. Runs take turns, so job boards and the shared key see one client at a time. Any failure is logged under that user's email and stays in their loop.
  - Table `user_secrets`: each user's Groq key and IMAP host, port, login and app password, encrypted with Fernet under `SECRETS_KEY` from `.env` (new; the deploy script makes one on the server). `PUT`/`DELETE /settings/secrets/groq` and `/settings/secrets/imap`; `GET /settings/secrets` returns which key is in use, tokens used and the mailbox host and login, never the key or password. Saving without `SECRETS_KEY` is refused (503).
  - Whose key: a user's own, else `GROQ_API_KEY` (the admin's), which others may use up to `GROQ_SHARED_TOKENS_PER_USER` tokens a day (default 50,000). Drafts record which key made them, so the share counts only shared-key tokens. Past it, tailoring by hand returns 429 and auto-tailoring stops. `GROQ_DAILY_TOKEN_LIMIT` for the shared key counts everyone's drafts with it. `ALERTS_IMAP_*` in `.env` is the admin's mailbox only.
  - Settings, Connections: a Groq key field and a mailbox form (the password is kept when left empty), with the existing Test buttons, now testing the user's own.
- Verified: 6 new tests in `tests/test_user_secrets.py`: encryption round trip; keys and passwords are stored encrypted and appear in no response; nothing saved without `SECRETS_KEY`; which key and mailbox the admin and another user get; the shared-key share stops manual tailoring (429) until the user adds a key; and two users on schedule each get their own queue while the other user's revoked key and missing mailbox fail only their own run and job. Full suite in the API container: 375 passed, 1 skipped. Browser test for the Connections forms; all 14 settings tests pass. A worker turn against the local database read the admin's saved schedule and sources.

### Day 32: Onboarding without JSON (done, 2026-12-02)
- Upload a CV as PDF or Word. Groq turns it into the master CV, which the user checks in the existing form before saving.
- A first-run wizard: target titles, level, locations or remote, and companies to watch. It saves these as the search preferences, with sensible default sources.
- **Done when:** a new user goes from invite to a first filled queue without touching JSON, a terminal or the README.
- Done:
  - `POST /cv/import` reads the text of a PDF (pypdf) or .docx (its XML), refuses scans, encrypted PDFs, `.doc` and files over 5 MB with a plain message, and asks Groq (prompt `cv_import_v1`, strict JSON schema) to copy the CV into its fields. Code then adds what the model shouldn't decide: unique ids for roles, projects and highlights, `YYYY-MM` dates, full links. Gaps are left empty and returned as notes. Nothing is saved; the CV form opens with the notes above it and the usual validation, so a missing start date blocks saving until filled in. It uses the user's Groq key or the shared one, and the shared budget's refusal (429) applies.
  - Search preferences gain `remote_only` (on-site and hybrid jobs are rejected) and `onsite_locations` (on-site or hybrid jobs there count as eligible, besides Kenya). Both are in Settings → Search.
  - `GET /settings/onboarding` says whether the wizard is needed (no CV and no saved search) and suggests titles and levels from the CV. `POST /settings/onboarding` saves the titles, levels, places and companies as the search preferences (threshold 45 if unset), search terms, title keywords and the schedule's sources.
  - `/welcome`: upload and check the CV (or keep an existing one), answer the questions, then "Save and find jobs" saves and starts the first fetch, and goes to the ingestion page. The queue sends new users there; "Skip for now" stops that, and the empty queue links back.
- Verified: 30 new tests in `tests/test_onboarding.py`, including reading PDF and Word files, refusing bad ones, dates and ids, upload errors (413, 422, 400, 502), suggestions, the sources each answer gives, on-site places and remote only, and a new user going from no CV to a queued job with no JSON body anywhere (the boards mocked). Browser tests: upload in Settings (a bad file, the notes, a missing date blocking save) and the whole wizard from the queue redirect to the first run, plus skipping. All mocked browser specs pass (49). Full suite in the API container: 405 passed, 1 skipped.

## Week 8: Phone-friendly and a manual (Phase 8)

Goal: someone who isn't technical can use Apta on their phone, with a short manual to follow.

### Day 33: Mobile layout (done, 2026-12-02)
- The queue, review screen, Applications and Settings work at 375 px wide. The review screen shows the job and the draft as tabs instead of side by side.
- Every keyboard shortcut also has a visible button (phones have no keyboard): tailor, approve, record the application, change a status, undo, notes, follow-up.
- Touch targets at least 44 px. The PDF opens or shares from the phone.
- **Done when:** the daily flow passes as an e2e test on a phone-sized viewport, and by hand on a real phone.
- Done:
  - Below 640 px: the header's links get their own row; the queue and Applications show cards instead of tables; their filters fold behind a "Filters" button; Applications opens a full-screen detail with a back button. Shortcut hints and footers are hidden, since phones have no keyboard.
  - The review screen is one pane with tabs Job, Bullets, Cover letter and PDF, the toolbar always shown, and ‹ › buttons for the previous and next job. "Not tailored yet" has a Tailor button.
  - Buttons for what was keyboard-only: on the queue, Open, Tailor and Reject/Restore for the selected job (desktop) and on every card (phone); Evidence on the review screen; each status, Undo, notes and follow-up in the Applications detail (these were already buttons).
  - Touch targets: under 640 px or with a touch pointer, buttons, links marked `touch`, tabs, selects, inputs and checkbox labels are at least 44 × 44 px. Text fields use 16 px type so iOS doesn't zoom in.
  - The PDF: "Open PDF" opens it in the phone's own viewer (phones can't show a PDF inside the page), "Share" hands the file to the share sheet (WhatsApp, email, Drive) where the browser supports it, and Download saves it. Same on the review screen and in Applications.
  - Settings: sections become a row of links, the companies table becomes stacked rows, the mailbox form a single column, and the CV versions table drops the date and draft-count columns. The ingestion page drops the breakdown columns.
  - The "no CV" banner links to Settings instead of a docker command.
- Verified: `e2e/mobile.spec.ts` runs at 375 × 812 with touch: queue card → Tailor → open → Job, Bullets and Cover letter tabs → Approve → Open/Share/Download the PDF (share stubbed and checked for the file) → Record application → Applications card → status, Undo, notes, follow-up → back. Every screen on the way, plus the empty queue, each Settings section, Ingestion and Welcome, is checked for sideways overflow and for controls under 44 px. All mocked browser specs pass (49; the auth spec timed out once on the first page compile and passed on re-run). Full suite in the API container: 406 passed, 1 skipped.
- Still to do by hand: the same flow on a real phone over Tailscale.

### Day 34: User manual (done, 2026-12-03)
- `docs/MANUAL.md` and an in-app Help page, written for non-technical users, with screenshots:
  - getting in: the invite, signing in, and installing Tailscale while access is private;
  - the daily flow: queue → tailor → review and approve → send the PDF → record the application → follow up;
  - what the score means, and what to check in a draft before approving it;
  - statuses and follow-ups; what Apta stores about you, and how to get it deleted.
- **Done when:** a non-technical tester applies for one real job using only the manual.
- Done:
  - `docs/MANUAL.md` in seven sections: getting in (Tailscale share + Google invite, and what to do when it fails), first-time CV and search setup, the daily flow, the two scores (pre and match), a seven-point check before approving, job and application statuses, and what Apta stores, what goes to Groq, and how to get everything deleted.
  - Six phone-size screenshots in `frontend/public/help/` (sign-in, queue, review with evidence, approved PDF, recording an application, an application with notes and a follow-up), made by `e2e/help.spec.ts` with `HELP_SHOTS=1` from made-up "ZZ" data. They show up on GitHub too.
  - `/help` in the app: a Help link in the top bar, a contents list, and the manual rendered from a copy (`src/content/manual.md`, refreshed by `pnpm manual`) by a small Markdown renderer that builds React elements (no new dependency). It opens without signing in, and the sign-in page links to "How to get in".
  - The production image now includes `public/`, which it didn't before, so the screenshots are served.
- Verified: `e2e/help.spec.ts`: the copy matches the docs, the headings and all six screenshots load, the contents links jump to their section, the page fits 375 px with 44 px targets, and it's reachable signed out. All mocked browser specs pass (51, plus the screenshot test skipped; on a just-started dev server three timed out on first page compiles and passed on re-run). Typecheck and lint pass. Full suite in the API container: 406 passed, 1 skipped.
- Still to do by hand: a non-technical tester applies for one real job using only the manual.

### Day 35: Running it for several people (done, 2026-12-03)
- Decide on access: Tailscale sharing per person (private, but each person installs an app), or a public HTTPS address (needs a domain, rate limiting on sign-in and a security review first).
- Automatic daily database backups off the server.
- A short privacy note, and account deletion that removes the user's data and PDFs.
- Check server size (the t4g.small has 2 GB) and AWS credits against the number of users.
- **Done when:** a second real person has used Apta for a week with their own data, and a backup has been restored as a test.
- Decided: **a public HTTPS address** on a free DuckDNS name, so invited people need only a browser and their Google account. Backups go to **S3**.
- Done:
  - Caddy in front (`docker-compose.public.yml`, `deploy/Caddyfile`): Let's Encrypt certificates, the web app on 443 and the API on 8443 (the same layout as behind Tailscale), HSTS, `nosniff`, a referrer policy, no framing by other sites, 10 MB request bodies. `deploy/deploy.sh` switches to it when the name isn't `*.ts.net`, sets `APTA_DOMAIN`, and removes Caddy again if you go back.
  - Sign-in rate limit per address (`AUTH_RATE_LIMIT`, 30 requests per 10 minutes; a sign-in is two), with "Too many sign-in attempts" on the sign-in page. The API trusts Caddy's `X-Forwarded-For` (`FORWARDED_ALLOW_IPS`), and Caddy discards any a client sends.
  - Security review for going public: only health and sign-in are open without a session; session tokens are stored hashed; cookies are HttpOnly, Secure and SameSite=Lax; the OAuth state is checked; uploads are capped at 5 MB; Next.js 15.5.29 has the React Server Components fix; no route fetches a URL a user controls (alert parsers build their own links on fixed hosts and fetch no pages), so the server's AWS role can't be reached that way; HOSTING asks for IMDSv2 with hop limit 1 as well, so containers can't reach it at all.
  - Backups: `deploy/backup.sh` dumps the database and packs the PDFs, checks the dump with `pg_restore --list`, and uploads both to S3 nightly from cron. The bucket is private, versioned, in another region, with 30-day expiry; the server's role may only add objects. `deploy/restore-test.sh` restores a dump into a scratch database and compares row counts per table with the live one (counts only), and checks the PDF archive.
  - Privacy: the manual's section 7 is now the privacy note (what's stored, what goes to Groq and Google, backups and how long they're kept, one cookie, no trackers, deletion), linked from the sign-in page. Section 1 no longer needs Tailscale.
  - Account deletion was already complete (`DELETE /auth/users/{id}` removes the account, all its rows and its PDF folder; `test_removing_a_user_removes_their_data_and_pdfs`). HOSTING now says the data leaves the backups within 30 days.
  - Server size: HOSTING has the check (memory, swap, per-container use, disk, load), the limits, and the step up to t4g.medium; plus the credits it draws on.
  - Follow-up after the first public deploy: the 09:00 UTC scheduled ingest was left open (no source finished after an hour), so the header said "ingesting" and "Ingest now" was refused. Now the worker closes its unfinished scheduled runs when it starts and the API closes its "Ingest now" runs, both as "interrupted (Apta restarted before the run finished)". Each source gets `INGEST_SOURCE_TIMEOUT_S` (300 s; a source normally takes well under 2 minutes) before it is recorded as timed out and the run moves on, so a hung board or mailbox can't hold the worker's one-at-a-time turn for every user. The last-resort stale window is now 2 hours. Tests: a restart closes only its own runs; a hung source times out while the next one still runs. Full suite: 410 passed, 1 skipped.
  - Follow-up: pages in the queue and Applications. Both asked for up to 200 rows and showed them all, so the queue kept growing with every scheduled run, and past 200 the rest never appeared. Now 50 a page (`Pager` in `src/components/ui`), with the page in the URL (`?page=2`) so a reload or Back from a job keeps it. The header shows the range ("51–100 of 342"), Previous/Next sit under the list, and `[`/`]` change page. New filters or a new sort go back to page 1, and a page past the end (the last jobs on it rejected, an old bookmark) goes to the last page. On the review screen, `[`/`]` carry on onto the next or previous page of the queue, and Back lands on that page. The API already paged (`limit`/`offset`, `total`); only the web app changed. `e2e/paging.spec.ts` covers it; all e2e specs except smoke pass (55 passed, 1 skipped), typecheck and lint pass.
- Verified: backend tests for the rate limit (window, per address, the redirect to `too_many`). Caddy run locally against the stack (`APTA_DOMAIN=localhost`): the web app and the API both answer over HTTPS with the headers above. `deploy/backup.sh` to a local folder, then `deploy/restore-test.sh` on it: every table's count matched the live database, and the PDF archive unpacked (the copies were deleted afterwards). `e2e/help.spec.ts` follows the sign-in page's Privacy link to section 7; the help, auth, mobile and states specs pass (one mobile test timed out on a first page compile and passed on re-run). Typecheck and lint pass. Full suite in the API container: 408 passed, 1 skipped.
- Still to do by you on AWS and the server (HOSTING sections 4 and Backups): Elastic IP, DuckDNS name, security group, `tailscale serve reset`, the Google redirect URI, deploy with the new name; the S3 bucket, role and cron; a restore test from a real S3 backup; the size check after a week with a second person.

### Day 38: Changing things after approval, and a CV that holds everything (done, 2026-12-11)
- Reopen an approved draft: `POST /drafts/{id}/reopen` copies it to revision N+1 in `draft` (content, AI output, keywords, cover letter; `generation_meta.reopened_from`), marks the approved one `superseded` and moves the job back to `in_review`. The job row is locked first, as approval does, so a reopen can't race a regeneration for the revision number. The old revision keeps its PDF file, and a recorded application keeps the copy it pinned. Review screen: **Reopen to edit**, with a dialog that says so.
- Edit the job from the review screen: **Edit job** on the Job side (title, company, location, description, through the existing `PATCH /jobs/{id}`). It stays locked while the job is analyzing or approved, and says to reopen. Each draft now stores a fingerprint of the job it was tailored to (`generation_meta.job_description.fingerprint`), and `job_changed` on `GET /drafts/{id}` says when the job was edited since; the review screen then offers Regenerate. Drafts from before the fingerprint say false.
- The master CV is the full record (`tailor_v8`): the model keeps only the roles that fit the posting, always including the most recent one (`<latest_role>` in the prompt; the check that every role was present now checks only that one). In Edit, **Remove role** and **+ Add role from your CV** (the role's highlights become bullets citing them, in the CV's order).
- Added keywords: up to 8 posting terms the CV's highlights clearly show without naming them ("SQL" from PostgreSQL work, "REST APIs" from FastAPI services). Each has `source_ids` and a `reason`; unknown or missing ids are errors that trigger the repair call. Never a tool, language, framework, cloud, database or certification the CV doesn't name. `normalize` moves a term the CV already names to matched, puts an unused one in skills, and keeps them out of missing. They show as **Added from your experience** with their evidence, and can be removed in Edit (which also drops them from skills and matched).
- Tests: backend reopen (copy, wrong state, reopen then approve keeps the sent PDF), `job_changed` before and after an edit and after regenerating, latest-role selection and checks, added keywords. `e2e/reopen.spec.ts` covers reopen, editing the job and adding a role back. Full suite in the API container: 440 passed, 1 skipped, 1 failed (`test_a_hung_source_times_out_and_the_others_still_run`, a timing test unrelated to this change, which passed when run again). Typecheck and lint pass; the reopen, states, mobile, applications and help specs pass (one states test and one help test timed out on a first page compile and passed on re-run).
- Re-pin after a reopen (done, 2026-12-15): an application recorded before a reopen kept the old revision's PDF with no way to change it. `POST /applications/{id}/repin` now pins the job's current approved revision (copied to `applied-r{N}.pdf`, new draft id, revision, SHA-256 and filename) and removes the earlier copy; status, dates and notes stay. 409 if the job isn't approved or the application already has that revision. It's never automatic, because only you know which PDF you sent. Review screen: when the approved revision is newer than the application's, the bar shows **Sent rN instead?** with a confirm dialog.
  - Tests: `test_repin_moves_the_application_to_the_reapproved_revision`, `test_repin_needs_an_approved_job`; `e2e/reopen.spec.ts` covers the button and dialog. Full suite in the API container: 443 passed, 1 skipped. Typecheck and lint pass; the reopen and applications specs pass.

---

## Backlog

- Application tracking moved to Week 6 (Days 26–27).
- Parsers for the alert senders the worker leaves unread (seen 1 Dec: jobindex.space, google.com, FlexJobs, Wellfound), once a sample of each is in `data/alert_samples/`. Check first whether the jobindex.space emails only repeat what the JobIndex API source already fetches. LinkedIn, BrighterMonday, Fuzu and MyJobMag alerts haven't been seen yet.
  - Wellfound: done (2 Dec). It reads the plain-text part, which links `wellfound.com/jobs/<id>-<slug>`; jobs are flagged `needs_description`.
  - FlexJobs: no parser. Its emails (notify@mg.flexjobs.com, 3 in 30 days) are marketing. One listed 3 jobs, each only a title, "US National" and a tracking link: no company, no job id, and all US-only. Apply needs a paid FlexJobs plan. Its "no parser" warning in the worker log is expected.
  - Google: done (2 Dec). These are Google job search alerts (notify-noreply@google.com) for the searches saved on Google: "tech jobs in Meru", "tech internships in nairobi", "internships meru". The job's Google id is read out of the compressed redirect link, and the job links to Google Jobs. The board it came from (MyJobMag, Fuzu, GoKazini...) is kept as "via". Google's pages aren't fetched, so jobs are flagged `needs_description`. A card without a "Work from home" chip is on-site.
  - jobindex.space: no parser (checked 2 Dec). The emails come from the saved searches on jobindex.space ("Software Engineering jobs, remote", "Data & Analytics jobs, remote"), which have no country filter: 1,760 new roles in one email, of which it shows the newest 10 per search. None of the 20 shown were in the database, and none were open to someone in Kenya (16 US- or India-only, 4 on-site in the US or Italy). The JobIndex API source already asks for what matters: remote jobs open to applicants in Kenya, and jobs located in Kenya. Its "no parser" warning is expected.
  - Seen in that check: `classify` calls "Reston, Virginia" and "Milano" "location unclear" instead of on-site abroad, because it only knows US states by abbreviation and doesn't know foreign cities.

## Risks and open questions

- **Job ingestion source:** Weeks 1–3 cover manual paste and bulk JSON import; Week 4 adds automatic ingestion. The risks there:
  - free job APIs change their terms or shut down (keep each adapter small and replaceable);
  - "remote" postings that are really US-only (the eligibility check marks unclear ones `unknown` rather than guessing);
  - alert emails that carry only a snippet, not the full description.
- **LLM reliability:** JSON mode plus the repair call and `source_ids` checks should cover most failures. If drafts still invent facts, add a second verification call.
- **PDF fonts and layout:** fixing fonts in the Docker image early (Day 8) avoids PDFs that look different between local runs and Docker.
- **Other people's data (Weeks 7–8):** holding someone else's CV, applications and inbox access makes you responsible for them. Keep it invite-only, encrypt secrets, back up, and let people delete their account. Don't make Apta public before Day 29–30 are done and reviewed.
- **Groq limits with several users:** the free tier's daily tokens are per key, so a shared key runs out sooner. Per-user keys avoid that.
- **Scope pressure:** if Week 3 runs over, cut the revision diff and the cover letter PDF first. Do not cut the `source_ids` evidence view; it is how the human review catches bad output.
