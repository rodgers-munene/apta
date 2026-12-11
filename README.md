# Apta

A human-in-the-loop job application pipeline. Apta takes in job postings, runs an LLM keyword-gap analysis against a master CV, writes tailored resume bullets and a cover letter, and renders an ATS-friendly PDF after you approve it.

| Path        | Stack                                                     |
|-------------|-----------------------------------------------------------|
| `backend/`  | FastAPI, SQLAlchemy 2 (async), Alembic, Groq, Jinja2, WeasyPrint |
| `frontend/` | Next.js 15 (App Router), TypeScript, Tailwind v4, pnpm    |
| `schema.sql`| Plain-SQL dump of the current schema, for reference only. Alembic is the source of truth. |

## Run locally

```bash
cp .env.example .env        # add GROQ_API_KEY
docker compose up --build
```

- Web: http://localhost:3000
- API: http://localhost:8000, which redirects to the interactive Swagger docs at `/docs` (ReDoc at `/redoc`, health check at `/health`)
- The API runs `alembic upgrade head` on start.

### First run

A new user (no CV, no search yet) opening the queue lands on `/welcome`:

1. **Your CV.** Upload it as a PDF or Word (.docx) file, up to 5 MB. Groq copies it into the master CV's fields, then the CV form opens with notes on anything to check (a missing start date, a year without a month). Nothing is saved until you press Save. Scanned images, password-protected PDFs and old `.doc` files are refused with a message saying what to upload instead. Reading uses Apta's Groq key (or the user's own, if they saved one).
2. **What you're looking for.** Job titles (suggested from the CV's latest jobs), levels (suggested from its years of experience), remote only or extra on-site places besides Kenya, and companies to watch on Greenhouse, Lever, Ashby or Workable.
3. **Save and find jobs** saves the answers as the search preferences, search terms and title keywords, schedules the job boards that need no key (plus Kenya's local board unless remote only, the companies' platforms, and alert emails if a mailbox is connected), and starts the first fetch.

"Skip for now" stops the redirect in that browser; the empty queue links back to the wizard. Endpoints: `POST /cv/import` (multipart `file`; returns the CV for review, saves nothing), `GET` and `POST /settings/onboarding`. Everything stays editable in Settings, and Settings → Master CV also has "Upload PDF or Word…".

### Load your master CV

```bash
cp backend/data/master_cv.example.json backend/data/master_cv.json   # then edit; file is gitignored
docker compose exec api python -m scripts.seed_cv
```

Each run with changed content creates a new active version, and rerunning an unchanged file does nothing. Give every role, project and highlight a unique lowercase `id` (e.g. `acme-latency`) and keep it stable across edits, because tailored bullets cite these ids. Dates use `YYYY-MM`.

CV endpoints: `GET /cv/active`, `GET /cv/versions` (with how many drafts used each), `GET /cv/{id}`, `POST /cv`, `POST /cv/{id}/activate`, and `GET /cv/{id}/preview` / `GET /cv/{id}/pdf` (`POST /cv/preview` for an unsaved body), which render the whole CV with the resume template. Or do all of it in Settings → Master CV: import `master_cv.json`, edit it with a form, compare versions, preview, export, and switch the active version. Saving always makes a new version, so past drafts keep the CV they cite.

Job endpoints: `POST /jobs`, `POST /jobs/bulk`, `GET /jobs` (filters: `status` (repeatable), `fetched_on`, `q`; `sort`/`order`/`limit`/`offset`), `GET /jobs/{id}`, `PATCH /jobs/{id}`. Posting the same `source_url` again returns the existing job (200) after tracking params are stripped. Duplicates are matched by URL only, never by title; the New job form says so and keeps what was pasted. Use the posting's own link, not a shared page such as a Glassdoor recruiter "matches" link, or leave the URL empty. By hand, a job can only be rejected or requeued; the other statuses are set by the pipeline.

### Tailoring

`POST /jobs/{id}/tailor` (optional body `{"instructions": "..."}`) returns 202 with the job in `analyzing` and runs in the background: Groq (`GROQ_MODEL`, default `openai/gpt-oss-120b`) gets the active CV without contact details, the output is checked against the CV (cited highlight ids, no new numbers, the most recent role present, added keywords citing real highlights) with one repair call if needed (it resends the CV and the first answer but not the posting, to stay under the tokens/min limit), and the result is stored as draft revision N+1 (earlier drafts become `superseded`). Poll `GET /jobs/{id}` until it is `in_review` or `failed`; on failure `error` says why, and tailoring again retries. Allowed from `queued`, `in_review` and `failed`. Jobs stuck in `analyzing` by a restart are marked `failed` on startup. Each draft's `generation_meta` records attempts, repaired problems, token usage and keyword cross-check flags.

Job descriptions are cleaned before prompting (HTML stripped, EEO/accommodation/privacy boilerplate dropped, cut to `JD_MAX_CHARS`, default 6000). Output checks come in three kinds: **errors** (unknown highlight ids, numbers not in the CV, missing roles, bullet counts, a tool named in a bullet or cover-letter sentence for a role/project whose CV entry doesn't show it) trigger a repair call and fail the run if they persist; **auto-fixes** (skills not spelled as in the CV are dropped, "missing" keywords that appear in the CV move to matched) are applied in code and listed in `generation_meta.auto_fixes`; **warnings** (filler words, cover-letter length, company not named, a project called an employer) are stored in `generation_meta.warnings` for review. Each LLM call is logged with model, latency, tokens and problem count.

Try the prompt without the DB pipeline: `docker compose exec api python -m scripts.try_tailor [job.json]`. Evaluate a prompt version over a folder of postings: `docker compose exec api python -m scripts.eval_tailor [folder]` (writes `data/eval/<prompt_version>/`, gitignored; paced for the rate limit). Drop real postings into `backend/data/sample_jobs/` as `{title, company, location, description}` JSON. Prompt history: `tailor_v3` needed a repair on 5/10 sample postings (skill spelling) and tied tools to the wrong job in cover letters; `tailor_v4` fixed skills in code (9/10 first try, ~5.9k tokens avg) and catches tool misattribution; `tailor_v5` writes cover letters in the first person. `tailor_v8` treats the master CV as the full record: it keeps only the roles that fit the posting (always the most recent one), and may add up to 8 posting terms the CV's highlights clearly show without naming ("SQL" from PostgreSQL work), each in `added_keywords` with the highlight ids and a reason. It never adds a tool, language, framework, cloud, database or certification the CV doesn't name. Cover letters can still overstate soft claims ("high-traffic", "led a team"), which no check catches, so read them before approving. The free tier also has a daily token cap, which `eval_tailor` stops at (today it ran out after about 25 runs). On Groq's free tier (8000 tokens/min) a tailoring run uses about 4k tokens, about 10k with a repair (split over two calls, the second without the posting), so back-to-back runs may wait on the rate limit.

### Tests

```bash
docker compose exec api pytest          # or: cd backend && .venv/bin/pytest
```

Tests run against a separate `apta_test` database that is created and migrated automatically. Each test is rolled back, so your real data is never touched.

- **PDF tests need WeasyPrint's system libraries**, so they are skipped on a host without Pango. Run the full suite in the container.
- **`tests/test_openapi.py` checks that `frontend/openapi.json` is up to date.** The container only mounts `backend/`, so that test runs on the host.
- **Snapshot tests** (`tests/test_snapshots.py`) compare the rendered resume HTML (template and CSS) and the view model with the files in `tests/snapshots/`. After an intended change, rewrite them and review the diff:

```bash
docker compose exec -u "$(id -u):$(id -g)" -e UPDATE_SNAPSHOTS=1 api pytest tests/test_snapshots.py
```

### Frontend API types

The frontend's API types are generated from the backend's OpenAPI spec, not written by hand. After changing an endpoint or schema:

```bash
cd backend && .venv/bin/python -m scripts.export_openapi   # writes frontend/openapi.json
cd frontend && pnpm gen:api                                 # writes src/lib/api-schema.d.ts
```

`src/lib/types.ts` gives the generated schemas short names, such as `TailoredDraft` and `JobStatus`. Commit all three files.

### Frontend

```bash
cd frontend && pnpm install && pnpm dev    # http://localhost:3000, talks to the API on :8000
pnpm typecheck && pnpm lint
```

- Data fetching goes through the hooks in `src/lib/queries.ts` (TanStack Query over the typed client in `src/lib/api.ts`). Components don't call `fetch` directly.
- Shared UI lives in `src/components/ui`.
- The queue (`/`) is keyboard-first: `j`/`k` move, `Enter` opens, `t` tailors, `x` rejects or restores, `n` adds a job, `/` searches, `[`/`]` change page. Press `?` for the full list. Filters, sort and page are kept in the URL. The queue and Applications show 50 rows a page (`PAGE_SIZE` in `src/components/ui/Pager.tsx`), with the range ("51–100 of 342") in the header and Previous/Next under the list; new filters or a new sort go back to page 1.
- The review screen (`/jobs/{id}`) shows the posting beside the draft. `[`/`]` move through the queue you came from, onto the next or previous page at its edge, `e` shows the CV evidence behind every bullet, `Esc` goes back, and `?rev=N` opens an older revision.
- On the review screen, `i` edits the draft (it saves as you type), `c` compares a revision with the previous one, `r` regenerates with an optional instruction, `⌘/Ctrl+Enter` approves and renders the PDF, and `d` downloads it. `1` `2` `3` switch between Bullets, Cover letter and PDF.
- Keyboard shortcuts are registered with `useHotkeys` from `src/lib/hotkeys.tsx`. Give a binding a `description` and it appears in the `?` cheat sheet.
- In Docker, the `web` service keeps `node_modules` in an anonymous volume. After adding a dependency, recreate it with `docker compose up --build -V web`.
- Every view has empty, loading and error states. An API that can't be reached says so (and how to start it), with a Retry. A missing job shows "Job not found". The queue warns when there is no active CV, before a tailor fails. The preview and PDF tabs fetch what they show, so a failed render shows its reason instead of raw JSON. A failed approve is explained next to the draft, and nothing is locked.

### End-to-end tests (Playwright)

They run against a stack that is already running; they don't start one.

```bash
cd frontend
pnpm exec playwright install chromium     # once; or set PLAYWRIGHT_CHROMIUM_PATH to an existing Chromium
pnpm e2e states                           # needs only the web app
pnpm e2e smoke                            # needs the full stack; makes one real Groq call
```

- **`e2e/states.spec.ts`** checks the empty, loading and error states. Every API request is answered by the test (`page.route`), with made-up data from `e2e/fixtures.ts`, so it needs no data and makes no LLM calls. It writes nothing.
- **`e2e/paging.spec.ts`** checks the pages in the queue and Applications (mocked like `states`, with 120 made-up jobs): 50 a page, the page in the URL, `[`/`]`, back to page 1 on a new filter, a page past the end, and the review screen's `]` crossing onto the next page.
- **`e2e/mobile.spec.ts`** runs the daily flow on a 375 px touch screen, by tapping only (mocked like `states`). On every screen it checks that nothing scrolls sideways and that every control is at least 44 px; a row meant to scroll sideways carries `data-scroll-x`.
- **`e2e/help.spec.ts`** checks the in-app manual (`/help`, open without signing in): it matches `docs/MANUAL.md`, every screenshot loads, and it fits a phone. The page reads a copy of the manual, `src/content/manual.md`; after editing `docs/MANUAL.md`, run `pnpm manual` to refresh it. `HELP_SHOTS=1 pnpm e2e help` retakes the screenshots in `public/help/`, with made-up "ZZ" data at phone size.
- **`e2e/smoke.spec.ts`** runs the main flow from the keyboard: `n` adds a job → it tailors → `i` edits the summary (the edit is checked on the server) → `⌘/Ctrl+Enter` approves → `d` downloads the PDF (checked to start with `%PDF`). It uses the real LLM on purpose: it is run by hand, and it proves the pipeline works, Groq included. That costs one call (about 5k tokens) per run.
  - It works on a throwaway job ("ZZ Smoke <timestamp>", with a unique company and URL), and only ever looks at a queue filtered to that job.
  - Afterwards it deletes the job, its drafts and its PDF through `docker compose exec`. Set `E2E_KEEP=1` to keep them.
- `E2E_BASE_URL` (default `http://localhost:3000`) and `E2E_API_URL` (default `http://localhost:8000`) point the tests elsewhere. They check that the page is Apta before pressing any keys. The API's `CORS_ORIGINS` must include the web origin.

### Using Neon instead of local Postgres

Set `DATABASE_URL` in `.env` to your Neon URL. Use the asyncpg driver and SSL:
`postgresql+asyncpg://USER:PASS@ep-xxx.neon.tech/apta?ssl=require`. Then remove the
`DATABASE_URL` override and the `depends_on: db` block from the `api` service in
`docker-compose.yml`.

### Backend without Docker

```bash
cd backend
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --reload
```


### Resume template

`backend/app/templates/resume.html.j2` + `resume.css` (inlined into the HTML, so browser preview and WeasyPrint see the same thing). It's ATS-friendly:
- one column with standard headings;
- real text only: no tables, icons or images;
- Liberation Sans (Arial's metrics), bundled in `backend/app/static/fonts` (SIL OFL) so the browser preview and the PDF use the same font files;
- title and dates kept in document order, with the dates on the heading's last line, so extracted text reads correctly even when a long heading wraps.

The template takes a flat view model (documented at the top of the template), `page_size` (`A4`/`Letter`) and `density` (`normal`/`compact`, for CVs that overflow one page). Preview it: `docker compose exec -u "$(id -u):$(id -g)" api python -m scripts.preview_resume [view.json] [--density compact] [--page-size Letter]` writes `backend/data/preview/resume.html` and `.pdf` (gitignored) and prints the page count. `backend/data/sample_resume.json` is a fictional sample.

### Rendering a draft

`GET /drafts/{id}/preview` returns the draft as resume HTML, built by `app/services/render.py`:
- **The draft supplies the wording.** That means the summary, the bullets and which skills to emphasize, all taken from `content`, so your edits show up.
- **The CV the draft was made from supplies the facts.** Titles, companies, dates and contact details come from that CV version (`master_cv_id`), so an edit can't change an employer or a date. A later CV version doesn't change older drafts.
- **Roles and projects keep the CV's order.** One you remove from the draft is left out. A `ref_id` that isn't in the CV returns 422.
- **`skills_to_emphasize` comes first, as a "Key Skills" line.** It is removed from the CV's own groups, so no skill is listed twice. To hide whole groups, set `RESUME_OMIT_SKILL_GROUPS` to a comma-separated list such as `Soft Skills`.
- **`?density=auto`, the default, uses the normal layout if it fits on one page.** Otherwise it uses compact, but only if compact is shorter: a resume that is two pages either way keeps the more readable normal layout. The response headers `X-Resume-Density` and `X-Resume-Pages` report which layout was used and the page count. `?density=normal|compact` forces one layout. `?page_size=A4|Letter` overrides `RESUME_PAGE_SIZE`.

### PDF output

`app/services/pdf.py` turns the preview HTML into a PDF with WeasyPrint:
- **The PDF is made from exactly the HTML `GET /drafts/{id}/preview` returns.** That HTML loads the bundled fonts from `/assets/fonts/...`. The browser gets them from the API, and WeasyPrint reads the same files from disk. WeasyPrint is refused every other fetch, so a PDF never depends on the network or on the fonts installed on the machine.
- **Files go to `storage/pdfs/{job_id}/r{revision}.pdf`** (`PDF_STORAGE_DIR`; in compose that is the `pdfs` volume). Re-rendering a revision overwrites its file, and the write is atomic.
- **The suggested download name is `Name_Company_Role.pdf`**, e.g. `Jane-Doe_Acme-Inc_Senior-Backend-Engineer.pdf`. It is ASCII only, and long titles are cut on a word.
- **Page count:** the layout is fitted as for the preview. A result longer than `RESUME_MAX_PAGES` (default 2) is still written, with a warning.
- **ATS check** (`app/services/ats.py`):
  - Every PDF's text is read back with pypdf, the way an applicant tracking system parses it.
  - It checks that the name, contact line, every heading, role, date, bullet and skill is there and in reading order.
  - It also checks that each of the draft's matched keywords appears in the text.
  - Problems are listed in the warnings: on approval they go in `generation_meta.pdf.warnings`. They never block the PDF.
  - A keyword the draft claims but no bullet uses is a cue to fix the wording.

Render drafts from the database:

```bash
# into storage, as the API will serve them (the volume is root's, so no -u)
docker compose exec -T api python -m scripts.render_pdf DRAFT_ID [--page-size Letter]
# or every draft into backend/data/preview/pdf (gitignored), to open on the host
docker compose exec -T -u "$(id -u):$(id -g)" api python -m scripts.render_pdf --all --out data/preview/pdf
```

The script prints each draft's ATS result and exits 1 if any text is missing or out of order.

### Reviewing and approving a draft

```
draft ──PATCH /drafts/{id}/content──▶ draft (edited)
draft ──POST /drafts/{id}/approve───▶ approved: PDF rendered, draft locked, job → approved
draft ──POST /jobs/{id}/tailor──────▶ superseded (a new revision becomes the draft)
approved ──POST /drafts/{id}/reopen─▶ superseded, plus an editable copy as revision N+1; job → in_review
```

- `GET /jobs/{id}/drafts` lists a job's revisions, newest first. `GET /drafts/{id}` returns one draft with:
  - `content`, which you edit and which the resume is rendered from;
  - `ai_output`, the model's original, which never changes, and `edited`, which says whether the two differ;
  - `generation_meta`;
  - `checks`;
  - `pdf`, once the draft is approved;
  - `job_changed`, true when the job's title, company, location or description was edited after this draft was tailored (regenerate to use the edits). Drafts from before this was recorded say false.
- **`checks` re-runs the tailoring checks on the current content, so it covers your edits too.**
  - `facts`: numbers that aren't in the cited highlight, tools the CV doesn't show for that role, skills that aren't in the CV.
  - `style`: filler words, long bullets, cover-letter length.
  - They are advice only, and never block an edit or an approval.
- **`PATCH /drafts/{id}/content` replaces the whole content.** Send the `content` from GET with your changes. It works only while the draft is `draft` (409 otherwise). An edit is rejected with 422 only if it would break the resume or its evidence trail: a `ref_id` that isn't a role or project in the CV, a role listed twice, or a `source_ids` entry that isn't a highlight of that role.
- **`POST /drafts/{id}/approve` needs the job to be `in_review`.**
  - It renders the PDF and records `pdf_path` (relative to `PDF_STORAGE_DIR`) and `approved_at`.
  - The page count, density and warnings go in `generation_meta.pdf`.
  - It then locks the draft and sets the job to `approved`.
  - A draft that can't be rendered returns 422, and nothing changes.
- **`POST /drafts/{id}/reopen` unlocks an approved draft for more changes.** It needs the draft and its job to be `approved` (409 otherwise). It copies the draft (content, AI output, keywords, cover letter) to revision N+1 in `draft`, records `reopened_from` in its `generation_meta`, marks the approved one `superseded` and moves the job back to `in_review`, which also lets `PATCH /jobs/{id}` edit the job's details again. The old revision keeps its PDF file, and a recorded application keeps the PDF copy it pinned, so what was sent stays on record. Approving the new revision renders a new PDF.
- **`GET /drafts/{id}/pdf` downloads `Name_Company_Role.pdf`.** Add `?inline=true` to show it in the browser instead. If the file is missing (for example after the volume was reset), it is rendered again from the locked content.
- **`GET /drafts/{id}/cover-letter` returns the cover letter, with your edits, as plain text.** Add `?download=true` to get a `.txt` file. There is no cover-letter PDF yet.

### Applications

Once a job is `approved`, record that you applied and follow it to an outcome:

```
applied ──▶ interviewing ──▶ offer
   │              │            │
   └──────────────┴────────────┴──▶ rejected | withdrawn
```

- **`POST /jobs/{id}/application` records it** (optional body: `applied_at`, `channel` (where: company site, LinkedIn, ...), `applied_url`, `notes`, `follow_up_on`). It needs the job `approved`, and one application per job (409 otherwise). The approved draft's PDF is copied to `{job_id}/applied-r{N}.pdf` with its SHA-256, so what was sent never changes. `GET /applications/{id}/pdf` serves that copy, and it is never re-rendered: if the copy is missing it returns 410.
- **`POST /applications/{id}/status`** (`{"status", "at"?, "note"?, "follow_up_on"?}`) moves it on. Each change is dated: `at` defaults to now, and it can't be in the future or before the previous change (422). Moving to `rejected` or `withdrawn` clears the follow-up. **`DELETE /applications/{id}/status/last`** undoes the latest change (not the first `applied`). The response's `next_statuses` and `can_undo` say what's possible.
- **`PATCH /applications/{id}`** changes `applied_at`, `channel`, `applied_url`, `notes` or `follow_up_on`. **`DELETE /applications/{id}`** forgets one recorded by mistake; the job stays approved.
- **`GET /applications`** filters by `status` (repeatable), `q`, `applied_from`/`applied_to` (local days, using the schedule's UTC offset) and `follow_up_due`. Sort by `applied_at`, `status_changed_at`, `follow_up_on` or `company`. `counts` has the number per status and the follow-ups due, over every filter except `status`. `GET /jobs/{id}/application` returns a job's application, or 404.

In the browser, **Applications** (in the top bar) lists them with status chips and counts, follow-ups due, date filters and search. Select one with `j`/`k`; `i`, `o`, `x` and `w` move it to interviewing, offer, rejected or withdrawn, `z` undoes, `n` edits notes and `f` the follow-up date. On the review screen of an approved job, `a` records the application.

## Production

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up --build -d
```

`docker-compose.prod.yml` overrides the dev stack. It keeps the same services, Postgres volume and PDF volume, so it sees the same data.
- **api:** the code is baked into the image (`apta-api:prod`), and uvicorn runs without `--reload`. Only `backend/data` is mounted, read-only, so `scripts.seed_cv` can read your CV. The CV file is in `.dockerignore`, so it never goes into an image.
- **worker:** the same `apta-api:prod` image, with `backend/data` mounted read-only except `backend/data/eval`, which stays writable so recorded postings can be saved.
- **web:** the `prod` target of `frontend/Dockerfile` runs `next build` when the image is built, then serves it with `next start` (`apta-web:prod`). There's no source mount and no file watching.
- **`NEXT_PUBLIC_API_URL` is compiled into the browser bundle.** If the browser reaches the API anywhere other than `http://localhost:8000`, set `PUBLIC_API_URL` before building, add the web origin to `CORS_ORIGINS`, set `PUBLIC_WEB_URL`, and register `PUBLIC_API_URL/auth/google/callback` with the Google client. The web app and the API must share a host name (only the port may differ), or the browser won't send the session cookie.
- **Back to dev:** `docker compose up --build -d`. The dev `web` service builds the Dockerfile's `dev` target.
- **Ports are published on 127.0.0.1 only.** Apta has a Google sign-in (invite-only), but it is meant for you and a few invited people, not the open internet. To host it on a server, see [docs/HOSTING.md](docs/HOSTING.md): an AWS EC2 server deployed with `deploy/deploy.sh`, reached privately over Tailscale or on a public HTTPS address through Caddy (`docker-compose.public.yml`, `deploy/Caddyfile`), with sign-in rate limited (`AUTH_RATE_LIMIT`). Nightly backups go to S3 (`deploy/backup.sh`), and `deploy/restore-test.sh` proves a backup restores.

## Ingestion

Apta can fetch jobs into the queue by itself: remote roles from anywhere that someone in Kenya can take, on-site and hybrid roles in Kenya, and the jobs in your alert emails. Each one gets a 0–100 pre-filter score from your CV, with no LLM. Postings you'd never apply for are stored as rejected, with the reasons, and never reach Groq.

- **Sources** live in `backend/app/ingest/sources/`, one adapter each with `fetch() -> list[RawPosting]`. `sample` is fictional test data (four "ZZ Sample" postings), never scheduled.

  | Source | What | Terms worth knowing |
  |---|---|---|
  | `remotive` | Remotive API, software-dev category | at most 4 requests a day (it runs at most every 6 h); link back; don't resubmit its jobs to other boards |
  | `remoteok` | Remote OK API | link back and mention Remote OK |
  | `arbeitnow` | Arbeitnow API (mostly Europe; most are filtered out) | a link back is appreciated |
  | `weworkremotely` | We Work Remotely: programming, back-end, full-stack and DevOps RSS feeds | |
  | `workingnomads` | Working Nomads API | |
  | `hn_hiring` | Hacker News "Who is hiring?", the newest monthly thread (Algolia API) | |
  | `jobindex` | JobIndex MCP: remote jobs that say Kenya-based applicants can apply, one search per `INGEST_SEARCH_TERMS` entry | automated use wants a paid plan, so it runs at most once a day |
  | `jobindex_kenya` | JobIndex MCP: jobs located in Kenya (on-site, hybrid or remote), one search per `INGEST_SEARCH_TERMS` entry | as `jobindex` |
  | `alerts` | job alert emails over IMAP (read-only). Parsers so far: Glassdoor. Jobs keep the board as their source (`glassdoor`) | only the dedicated alerts mailbox in `ALERTS_IMAP_*` |
  | `greenhouse`, `lever`, `ashby`, `workable` | company job boards listed in `backend/data/companies.json` | public board feeds |

  `companies.json` is gitignored (it says who you're watching); copy `backend/data/companies.example.json` to start. An entry is the board slug from its URL, or `{"slug", "name"}`.
- **Remote eligibility** (`app/ingest/remote.py`): every posting gets a `remote_scope` (`worldwide | region | country | onsite | unknown`) and, in `ingest_meta`, `remote_eligible` (true / false / null) with `remote_why` in plain words ("remote only from US, Canada", "timezones UTC-2 to UTC+4"). "Anywhere", "worldwide", Kenya, Africa, EMEA or a timezone range covering UTC+3 count as eligible. Named countries or regions, "US only", "must reside in…" or "authorized to work in…" don't, and those postings are filtered out ("not open to Kenya: …"). Unclear ones are kept as `unknown`. A place in the title ("(Remote @ Colombia)", "– UK") beats the board's region field, and a "worldwide" listing whose text says otherwise is kept as `unknown`. A source that knows better (JobIndex's Kenya filter) overrides the text rules.
- **Title filter:** a posting is kept only if its title contains one of `INGEST_TITLE_KEYWORDS`, which keeps sales, support and the like out of the queue.
- **Full descriptions:** JobIndex search results carry a short blurb. For postings that are about to be added (not duplicates, not filtered, not in a dry run), the source fetches the full text, at most `JOBINDEX_MAX_DETAILS` per run, and the posting is checked again.
- **Pacing:** a source can set `min_hours_between_runs` (Remotive 6, HN 12, JobIndex 24); scheduled runs skip it until then. Manual runs always go.
- **Each posting** is cleaned (HTML to text, tracking parameters stripped from the URL) and queued as a normal job. Postings with no description are queued with a placeholder and `ingest_meta.needs_description`, and postings older than `INGEST_MAX_AGE_DAYS` are skipped.
- **Duplicates:** a posting is skipped if its URL is already saved, if the same source sent the same id before, or if a job with the same company and title (ignoring "Inc", "Ltd", "(Remote)" and the like) was added in the last `INGEST_DEDUPE_DAYS`, from any source or by hand.
- **Pre-filter score** (`app/ingest/scoring.py`), out of 100 with the weights in `search.json`: skills 40 (the posting's tech terms found on your CV; "nice to have" terms count half), title 25 (closeness to `target_titles`; support, sales and similar roles get little), seniority 15, freshness 10 and remote eligibility 10. Each part keeps a one-line reason, the "why". A job below `threshold`, or caught by a hard filter in `search.json`, is stored as `rejected` with `ingest_meta.rejected_because`, so `x` in the queue brings it back. Hard-filtered postings aren't even fetched for their full description.
- **Auto-tailor** (off by default): with `AUTO_TAILOR_TOP_N=3` the worker tailors the day's 3 best new queued jobs after its runs, one a minute, and stops before `GROQ_DAILY_TOKEN_LIMIT`. Rejected jobs are never tailored.
- **Runs:** each source gets an `ingest_runs` row (fetched, new, rejected, duplicate, filtered, errors). One failing source is retried once, recorded, and doesn't stop the others. Only one run per user goes at a time. A source that takes longer than `INGEST_SOURCE_TIMEOUT_S` (5 minutes) is stopped and recorded as timed out, and the run moves on. Runs cut short by a restart (a deploy) are closed as interrupted when the worker or the API starts again, and any run still open after 2 hours no longer blocks a new one.
- **Every user's schedule:** the worker runs each user on their own schedule, sources, search preferences, Groq key and mailbox, one user's run at a time. A user's failure (a wrong IMAP password, a revoked Groq key) is logged and recorded on their runs; the others carry on.
- **Groq keys and mailboxes:** every user tailors and reads CVs with Apta's `GROQ_API_KEY`, with no per-user cap unless `GROQ_SHARED_TOKENS_PER_USER` is set above 0 (then tailoring past it gets a 429); `GROQ_DAILY_TOKEN_LIMIT` caps auto-tailoring across everyone. A user may still save their own Groq key, and their alerts mailbox, in Settings, Connections. These are encrypted with `SECRETS_KEY` and never sent back to the browser. `ALERTS_IMAP_*` in `.env` is the admin's mailbox only.
- **Whose data:** every user has their own CV, jobs, drafts, applications, settings and runs. Scripts act as `APTA_USER` if set, else `ADMIN_EMAIL` (for example `APTA_USER=someone@example.com python -m scripts.seed_cv`).

```bash
# in the api container (or backend/.venv on the host)
python -m scripts.ingest --list                      # the sources, and which are scheduled
python -m scripts.ingest --source sample --dry-run   # what would be added; writes nothing
python -m scripts.ingest --source remoteok --dry-run --all  # ...and every filtered posting, with the reason
python -m scripts.ingest --source sample             # run it for real
python -m scripts.ingest                             # run the INGEST_SOURCES once
```

- **API:** `GET /ingest/sources`, `GET /ingest/runs?source=&limit=`, and `POST /ingest/run` (`{"sources": [...]}`, or empty for the scheduled ones). It returns 202 and runs in the background, or 409 while another run is going.
- **Schedule:** the `worker` compose service (`python -m scripts.ingest --loop`) runs each user's scheduled sources, by default at 06:00 EAT and then every 6 hours. With no source on, it only logs that nothing is scheduled. It re-reads the settings every minute, so changes need no restart.
- **Settings:** the Settings page (`/settings`, `mod+s` to save) edits the schedule, ingestion limits, search preferences (with a live count of how many of the last 7 days' jobs a threshold would queue), companies (with a Check that fetches the board once), auto-tailor, alert emails and resume output. These values are saved in the `settings` table through `GET`/`PATCH /settings`. Each value is the saved one, else `.env` (see `.env.example`), else the default. `null` resets a value. Each user's Groq key and IMAP login are saved encrypted with `PUT`/`DELETE /settings/secrets/groq` and `/settings/secrets/imap`; `GET /settings/secrets` says only which key and mailbox are in use, and `POST /settings/test/groq` and `/settings/test/imap` check them.
- **Dashboard:** the queue has Source and Pre (pre-filter score) columns. Hover the score for the reasons. There is also a source filter and a "new since yesterday" view (`?new=1`). The review header shows the source, remote scope, the score and a link to the original posting. **Ingestion** (`/ingest`) shows the last run per source with its counts and errors, "Ingest now" (and Run per source), and the jobs filtered out in the last 24 hours, with a Restore button each.
- **Backups:** before a schema change, `docker compose exec -T db pg_dump -U apta -Fc apta > backups/apta-$(date +%F).dump`. `backups/` is gitignored, because the dump holds your CV and jobs. On the server, `deploy/backup.sh` does this every night (docs/HOSTING.md, Backups), and `deploy/restore-test.sh <dump>` restores one into a scratch database and compares row counts.

### Preference files

All three are gitignored, since they say what you're looking for and who you're watching. Copy the `.example.json` next to each to start. Keys starting with `_` are comments. On first start, `search.json` and `companies.json` are imported into the settings table, once. After that, the saved copy wins and the file is only what a reset falls back to, so later edits to the file have no effect until you reset.

| File | What it sets | Without it |
|---|---|---|
| `backend/data/search.json` | `threshold`, `target_titles`, `levels`, `years_experience`, `blocked_titles`, `blocked_keywords`, `skip_companies`, `max_age_days`, `employment_types` (each on or off), `extra_skills` / `ignore_skills`, and the score `weights` | every posting is scored, none rejected |
| `backend/data/companies.json` | company boards for `greenhouse`, `lever`, `ashby` and `workable` | those sources fetch nothing |
| `backend/data/master_cv.json` | your CV (load it with `scripts.seed_cv`); its skills and titles drive the score | no scoring by skills; tailoring fails |

A broken `search.json` fails the run with the error, rather than letting everything through. To pick a threshold from real postings, record them for a week and label them:

```bash
python -m scripts.ingest --dry-run --source jobindex_kenya --save data/eval/postings   # each day
python -m scripts.score_check data/eval/postings/*.jsonl --template data/eval/labels.csv  # fill in y/n
python -m scripts.score_check data/eval/postings/*.jsonl --labels data/eval/labels.csv    # threshold sweep
```

### Adding a company

Find the company's careers page. If its URL is `boards.greenhouse.io/<slug>`, `jobs.lever.co/<slug>`, `jobs.ashbyhq.com/<slug>` or `apply.workable.com/<slug>`, add the slug to that list in `companies.json` (or `{"slug": ..., "name": ...}` when the board doesn't give the name). Or add it in Settings → Companies and press Check. Then check it with `python -m scripts.ingest --source greenhouse --dry-run --all`, and turn the source on in Settings → Schedule (or `INGEST_SOURCES`).

### Adding a source

1. Write an adapter in `backend/app/ingest/sources/`: a class with a stable `name` (stored in `jobs.source`), a `description`, and `async def fetch(self, http) -> list[RawPosting]`. Optionally add `min_hours_between_runs` to respect the board's limits, and `enrich(http, posting)` to fetch a full description. Set `remote_scope` or `eligible` on a posting only when the board knows better than the text rules.
2. Register it in `REGISTRY` in `sources/__init__.py`, and give it a display name in `frontend/src/lib/jobLabels.ts`.
3. Test it against a saved response in `backend/tests/fixtures/ingest/` (see `test_sources.py`), never the live site.
4. Run `--dry-run --all` on the real thing, then add it to `INGEST_SOURCES`.

For a new kind of alert email, add a parser in `backend/app/ingest/alerts/parsers/` keyed by the sender's domain, and test it on a scrubbed sample with no personal details.

## Data model

- **master_cvs**: versioned and append-only. The whole CV is stored in `data` (JSONB), validated by `app/schemas/master_cv.py`. Each highlight has a stable `id`. A partial unique index allows only one `is_active` row.
- **jobs**: the daily queue. Columns are title, company, description, source URL (unique, for dedupe), `dedupe_key` (company + title, for duplicates across sources), the ingestion fields `external_id`, `posted_at`, `employment_type`, `remote_scope`, `prefilter_score` and `ingest_meta`, `status` (`queued → analyzing → in_review → approved | rejected | failed`) and `fetched_on`.
- **ingest_runs**: one row per source per ingestion run, with its counts and any error.
- **alert_emails**: the alert emails already read (Message-ID, board, received time, posting count), so none is read twice.
- **tailored_drafts**: one row per LLM generation. A regeneration adds revision N+1. `ai_output` is the raw LLM response and is never changed. `content` holds your edits, and the PDF is rendered from it. Both follow `app/schemas/tailoring.py`. Each bullet cites the master-CV highlight ids it came from (`source_ids`), so the reviewer can check every claim. Only one draft per job can be approved.
- **applications**: one per approved job: the pinned draft, revision and PDF copy (path, SHA-256, filename), `status` (`applied → interviewing → offer | rejected | withdrawn`), `applied_at`, `status_changed_at`, `channel`, `applied_url`, `notes` and `follow_up_on`.
- **application_events**: one row per status change, with the date it happened and a note. The first is always `applied`.

## Schema changes

```bash
cd backend
.venv/bin/alembic revision --autogenerate -m "describe change"
.venv/bin/alembic upgrade head
```
