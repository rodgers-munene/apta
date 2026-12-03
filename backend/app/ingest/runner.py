"""Fetch -> normalise -> filter -> dedupe -> score -> insert, with one `ingest_runs` row per source.

Filtered postings (too old, off-topic title, not open to Kenya) and duplicates are not stored.
The rest are scored (app.ingest.scoring) and stored: `queued` at or above the search.json
threshold, `rejected` below it or on a hard filter, with the reasons in ingest_meta.

A run has two steps, like tailoring: `claim` (fast, in the request: refuses when another
run is in progress and records the runs as started) and `process` (slow, in the
background or the worker: fetches and writes). `dry_run` does the same checks and
writes nothing.
"""

import asyncio
import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Literal

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.config import get_settings
from app.db.owner import user_lock
from app.ingest.base import RawPosting, Source
from app.ingest.remote import classify
from app.ingest.scoring import Scorer, SearchFileError, load_prefs
from app.models import IngestRun, Job, JobStatus
from app.models.job import RemoteScope
from app.schemas.master_cv import MasterCVData
from app.services import master_cv as cv_service
from app.services.jd_clean import html_to_text
from app.services.jobs import dedupe_key, normalize_url, same_role
from app.services.pipeline import SessionFactory

log = logging.getLogger(__name__)

Trigger = Literal["schedule", "api", "cli"]
Outcome = Literal["new", "rejected", "duplicate", "filtered", "error"]

# Postgres advisory lock id for "an ingest run is being claimed" (any constant works).
_CLAIM_LOCK = 0x41707461  # "Apta"
# A run unfinished for this long is assumed dead and no longer blocks. Restarts are cleared at
# startup (recover_interrupted) and each source has a time limit (INGEST_SOURCE_TIMEOUT_S), so
# this is only the last resort; it is long enough not to cut short a slow run of many sources.
STALE_AFTER = timedelta(hours=2)
INTERRUPTED = "interrupted (Apta restarted before the run finished)"
NO_DESCRIPTION = "(No description came with this posting. Open the posting link and paste it here.)"
USER_AGENT = "Apta/0.1 (personal job search; low volume)"


class IngestBusy(Exception):
    """Another ingest run is still in progress."""


@dataclass
class PostingResult:
    title: str
    company: str
    url: str | None
    outcome: Outcome
    reason: str = ""
    job_id: uuid.UUID | None = None
    remote_scope: str | None = None
    remote_why: str | None = None
    score: int | None = None
    posted_at: datetime | None = None
    values: dict | None = field(default=None, repr=False)  # the job's columns, for new and rejected


@dataclass
class SourceReport:
    source: str
    run_id: uuid.UUID | None = None  # None for dry runs
    fetched: int = 0
    error: str | None = None  # the fetch failed
    results: list[PostingResult] = field(default_factory=list)

    def count(self, outcome: Outcome) -> int:
        return sum(r.outcome == outcome for r in self.results)

    @property
    def errors(self) -> int:
        return self.count("error") + (1 if self.error else 0)


# --- normalise & filter --------------------------------------------------------------


def _clip(value: str | None, n: int) -> str | None:
    value = " ".join((value or "").split())
    return value[:n] or None


def to_job_values(raw: RawPosting, source: str) -> dict:
    """Column values for a new job. Raises ValueError for a posting that can't be a job.

    `source` is the adapter's name; a posting's own `raw.source` wins (alert emails).
    """
    if raw.source and raw.source != source:
        raw = replace(raw, meta={"via": source, **raw.meta})
        source = raw.source
    title, company = _clip(raw.title, 300), _clip(raw.company, 200)
    if not title or not company:
        raise ValueError("missing title or company")
    url = raw.url.strip() if raw.url else None
    if url and not url.lower().startswith(("http://", "https://")):
        url = None
    description = html_to_text(raw.description or "")
    meta = {"source": source, **raw.meta}
    if raw.location:
        meta["raw_location"] = raw.location
    if not description:
        description = NO_DESCRIPTION
        meta["needs_description"] = True
    remote = classify(raw.location, description, raw.remote, title)
    eligible, why = remote.eligible, remote.why
    if raw.eligible is not None and raw.eligible != eligible:  # the source knows better
        eligible, why = raw.eligible, meta.pop("eligible_why", None) or why
    meta.pop("eligible_why", None)
    meta["remote_eligible"], meta["remote_why"] = eligible, why
    posted_at = raw.posted_at
    if posted_at and posted_at.tzinfo is None:
        posted_at = posted_at.replace(tzinfo=timezone.utc)
    return {
        "title": title,
        "company": company,
        "location": _clip(raw.location, 200),
        "source": source,
        "source_url": normalize_url(url) if url else None,
        "description": description,
        "external_id": _clip(raw.external_id, 200),
        "posted_at": posted_at,
        "employment_type": _clip(raw.employment_type, 30),
        "remote_scope": raw.remote_scope or remote.scope,
        "ingest_meta": meta,
        "dedupe_key": dedupe_key(company, title),
    }


def allow_onsite_in(values: dict, places: list[str]) -> None:
    """An on-site or hybrid job outside Kenya, in one of the user's own places, is open to them."""
    meta = values["ingest_meta"]
    if not places or meta.get("remote_eligible") is not False or values["remote_scope"] != RemoteScope.onsite:
        return
    loc = (values.get("location") or "").lower()
    for place in places:
        if place.strip() and re.search(r"(?<![a-z])" + re.escape(place.strip().lower()) + r"(?![a-z])", loc):
            meta["remote_eligible"], meta["remote_why"] = True, f"on-site or hybrid in {place.strip()} (your locations)"
            return


def filter_reason(values: dict, now: datetime) -> str | None:
    """Why a posting is skipped before it reaches the queue, or None to keep it.

    Only cheap, clear-cut rules: too old, a title with none of INGEST_TITLE_KEYWORDS, or a
    job that can't be done from Kenya. Filtered postings aren't stored; the score and the
    search.json filters (which store the job as rejected) come after this.
    """
    settings = get_settings()
    posted = values["posted_at"]
    max_age = timedelta(days=settings.ingest_max_age_days)
    if posted and now - posted > max_age:
        return f"posted {(now - posted).days} days ago (limit {max_age.days})"
    keywords = settings.ingest_title_keyword_list
    title = values["title"].lower()
    if keywords and not any(re.search(r"(?<![a-z])" + re.escape(k), title) for k in keywords):
        return "title has none of the INGEST_TITLE_KEYWORDS"
    if values["ingest_meta"].get("remote_eligible") is False:
        return f"not open to Kenya: {values['ingest_meta'].get('remote_why')}"
    return None


# --- dedupe ----------------------------------------------------------------------------


async def _duplicate_reason(session, values: dict, now: datetime) -> str | None:
    if values["source_url"]:
        if await session.scalar(select(Job.id).where(Job.source_url == values["source_url"])):
            return "same posting URL"
    if values["external_id"]:
        if await session.scalar(
            select(Job.id).where(Job.source == values["source"], Job.external_id == values["external_id"])
        ):
            return "same source id"
    since = now - timedelta(days=get_settings().ingest_dedupe_days)
    title = values["dedupe_key"].partition("|")[2]
    rows = await session.execute(
        select(Job.source, Job.dedupe_key).where(
            func.split_part(Job.dedupe_key, "|", 2) == title, Job.created_at >= since
        )
    )
    other = next((src for src, key in rows if key and same_role(key, values["dedupe_key"])), None)
    if other is not None:
        return f"same company and title as a job from {other} in the last {get_settings().ingest_dedupe_days} days"
    return None


# --- claim & process -------------------------------------------------------------------


async def claim(session_factory: SessionFactory, sources: Sequence[Source], trigger: Trigger) -> list[uuid.UUID]:
    """Record a run per source as started. Raises IngestBusy if another run hasn't finished."""
    now = datetime.now(timezone.utc)
    async with session_factory() as session:
        # Serialise this user's claims, so two requests can't both see "nothing running".
        await user_lock(session, _CLAIM_LOCK)
        await session.execute(
            update(IngestRun)
            .where(IngestRun.finished_at.is_(None), IngestRun.started_at < now - STALE_AFTER)
            .values(finished_at=now, error="interrupted (the run stopped without finishing)", ok=False)
        )
        running = await session.scalar(
            select(IngestRun.source).where(IngestRun.finished_at.is_(None)).limit(1)
        )
        if running is not None:
            raise IngestBusy(f"An ingest run ({running}) is still in progress.")
        ids = []
        for src in sources:
            run = IngestRun(source=src.name, trigger=trigger)
            session.add(run)
            await session.flush()
            ids.append(run.id)
        await session.commit()
        return ids


async def recover_interrupted(session, triggers: Sequence[Trigger]) -> int:
    """Close runs a restart cut short. A run lives in the process that started it (the worker
    for `schedule`, the API's background tasks for `api`), so when that process starts, its
    unfinished runs are dead. Pass a system session to cover every user."""
    ids = (
        await session.scalars(
            update(IngestRun)
            .where(IngestRun.finished_at.is_(None), IngestRun.trigger.in_(list(triggers)))
            .values(finished_at=func.now(), error=INTERRUPTED, errors=1, ok=False)
            .returning(IngestRun.id)
        )
    ).all()
    await session.commit()
    return len(ids)


async def _fetch(src: Source, http: httpx.AsyncClient) -> list[RawPosting]:
    attempts = max(1, get_settings().ingest_fetch_attempts)
    for attempt in range(1, attempts + 1):
        try:
            return await src.fetch(http)
        except Exception as e:
            if attempt == attempts:
                raise
            log.warning("ingest %s: fetch attempt %d failed (%s); retrying", src.name, attempt, e)
            await asyncio.sleep(2 * attempt)
    return []


async def load_scorer(session_factory: SessionFactory) -> Scorer:
    """search.json plus the active CV. Raises SearchFileError for a broken search.json."""
    prefs = load_prefs()
    async with session_factory() as session:
        row = await cv_service.get_active(session)
    cv = MasterCVData.model_validate(row.data) if row else None
    if cv is None:
        log.warning("no active master CV: postings are scored without skills or CV titles")
    return Scorer(prefs, cv)


async def _process_one(
    session_factory: SessionFactory,
    src: Source,
    http: httpx.AsyncClient,
    run_id: uuid.UUID | None,
    scorer: Scorer,
) -> SourceReport:
    report = SourceReport(source=src.name, run_id=run_id)
    if bind := getattr(src, "bind", None):
        bind(session_factory)
    try:
        raws = await _fetch(src, http)
    except Exception as e:
        report.error = f"{type(e).__name__}: {e}"[:1000]
        raws = []
    report.fetched = len(raws)

    now = datetime.now(timezone.utc)
    seen_urls: set[str] = set()
    seen_keys: set[str] = set()
    enrich = getattr(src, "enrich", None)

    async def judge(session, values: dict) -> tuple[Outcome, str] | None:
        allow_onsite_in(values, scorer.prefs.onsite_locations)
        if reason := filter_reason(values, now):
            return "filtered", reason
        if values["source_url"] in seen_urls or any(same_role(k, values["dedupe_key"]) for k in seen_keys):
            return "duplicate", "listed twice in this fetch"
        if reason := await _duplicate_reason(session, values, now):
            return "duplicate", reason
        return None

    async with session_factory() as session:
        for raw in raws:
            try:
                values = to_job_values(raw, src.name)
            except Exception as e:
                report.results.append(PostingResult(raw.title, raw.company, raw.url, "error", str(e)))
                continue
            res = PostingResult(values["title"], values["company"], values["source_url"], "new")
            report.results.append(res)
            verdict = await judge(session, values)
            hard_filtered = verdict is None and bool(scorer.hard_reasons(values, now))
            if verdict is None and not hard_filtered and enrich is not None and run_id is not None:
                # Worth adding: let the source fill in what the listing left out, then check again
                # (the full description can show it isn't open to Kenya after all).
                try:
                    values = to_job_values(await enrich(http, raw), src.name)
                    verdict = await judge(session, values)
                except Exception as e:
                    log.warning("ingest %s: enrich failed for %r (%s); keeping the listing", src.name, raw.title, e)
            res.remote_scope = values["remote_scope"].value if values["remote_scope"] else None
            res.remote_why = values["ingest_meta"].get("remote_why")
            res.posted_at, res.url = values.get("posted_at"), values["source_url"]
            if verdict is not None:
                res.outcome, res.reason = verdict
                continue
            score = scorer.score(values, now)
            res.score = values["prefilter_score"] = score.total
            values["ingest_meta"] = {**values["ingest_meta"], "score": score.as_meta(scorer.prefs.threshold)}
            if score.rejected:
                values["status"] = JobStatus.rejected
                values["ingest_meta"]["rejected_because"] = score.rejected
                res.outcome, res.reason = "rejected", "; ".join(score.rejected)
            res.values = values
            seen_keys.add(values["dedupe_key"])
            if values["source_url"]:
                seen_urls.add(values["source_url"])
            if run_id is None:
                continue  # dry run: would be new
            job_id = await session.scalar(
                insert(Job).values(**values).on_conflict_do_nothing().returning(Job.id)
            )
            if job_id is None:  # another insert won the race on a unique column
                res.outcome, res.reason, res.score = "duplicate", "already saved", None
            else:
                res.job_id = job_id

        if run_id is not None:
            if after_run := getattr(src, "after_run", None):
                await after_run(session, report)
            problems = [f"{r.title}: {r.reason}" for r in report.results if r.outcome == "error"][:5]
            await session.execute(
                update(IngestRun)
                .where(IngestRun.id == run_id)
                .values(
                    finished_at=func.now(),
                    fetched=report.fetched,
                    new=report.count("new"),
                    rejected=report.count("rejected"),
                    duplicate=report.count("duplicate"),
                    filtered=report.count("filtered"),
                    errors=report.errors,
                    error=report.error or ("; ".join(problems) or None),
                    ok=report.error is None,
                )
            )
        await session.commit()

    log.info(
        "ingest %s%s: fetched=%d new=%d rejected=%d duplicate=%d filtered=%d errors=%d%s",
        src.name, " (dry run)" if run_id is None else "", report.fetched, report.count("new"),
        report.count("rejected"), report.count("duplicate"), report.count("filtered"), report.errors,
        f" fetch failed: {report.error}" if report.error else "",
    )
    return report


async def process(
    session_factory: SessionFactory,
    sources: Sequence[Source],
    run_ids: Sequence[uuid.UUID | None],
    *,
    http: httpx.AsyncClient | None = None,
) -> list[SourceReport]:
    """Run each source in turn. One source failing never stops the others."""
    from app.services import settings_store  # imports the schemas, which import this package

    await settings_store.refresh_with(session_factory)  # this run uses the latest saved settings
    settings = get_settings()
    own = http is None
    http = http or httpx.AsyncClient(
        timeout=settings.ingest_http_timeout_s, follow_redirects=True, headers={"User-Agent": USER_AGENT}
    )
    reports = []

    async def failed(src: Source, run_id: uuid.UUID | None, error: str) -> None:
        report = SourceReport(source=src.name, run_id=run_id, error=error[:1000])
        reports.append(report)
        if run_id is not None:
            async with session_factory() as session:
                await session.execute(
                    update(IngestRun).where(IngestRun.id == run_id)
                    .values(finished_at=func.now(), errors=1, error=report.error, ok=False)
                )
                await session.commit()

    try:
        try:
            scorer = await load_scorer(session_factory)
        except SearchFileError as e:  # don't queue everything unfiltered; say why each run failed
            log.error("ingest: %s", e)
            for src, run_id in zip(sources, run_ids, strict=True):
                await failed(src, run_id, str(e))
            return reports
        limit = settings.ingest_source_timeout_s
        for src, run_id in zip(sources, run_ids, strict=True):
            try:
                reports.append(
                    await asyncio.wait_for(_process_one(session_factory, src, http, run_id, scorer), limit)
                )
            except TimeoutError:
                log.error("ingest %s: no result after %.0f s; stopped it", src.name, limit)
                await failed(src, run_id, f"timed out after {limit:.0f} s (INGEST_SOURCE_TIMEOUT_S)")
            except Exception as e:  # a bug or DB error in one source: record it and move on
                log.exception("ingest %s crashed", src.name)
                await failed(src, run_id, f"{type(e).__name__}: {e}")
    finally:
        if own:
            await http.aclose()
    return reports


async def due(session_factory: SessionFactory, sources: Sequence[Source], now: datetime) -> list[Source]:
    """The sources a scheduled run should include now."""
    out = []
    async with session_factory() as session:
        for src in sources:
            gap = float(getattr(src, "min_hours_between_runs", 0) or 0)
            if gap > 0:
                last = await session.scalar(
                    select(func.max(IngestRun.started_at)).where(IngestRun.source == src.name, IngestRun.ok.is_(True))
                )
                # A little slack, so a 6 h gap doesn't miss the 6-hourly slot by a few seconds.
                if last is not None and now - last < timedelta(hours=gap) - timedelta(minutes=10):
                    log.info("ingest %s: skipped, last run %s (runs at most every %g h)", src.name, last, gap)
                    continue
            out.append(src)
    return out


async def run(
    session_factory: SessionFactory,
    sources: Sequence[Source],
    *,
    trigger: Trigger,
    dry_run: bool = False,
    http: httpx.AsyncClient | None = None,
) -> list[SourceReport]:
    """Claim and process in one go (the CLI and the worker). Dry runs record nothing.

    Scheduled runs skip a source whose last successful run was less than its
    `min_hours_between_runs` ago (JobIndex once a day, Remotive at most 4 times a day...).
    """
    if trigger == "schedule":
        sources = await due(session_factory, sources, datetime.now(timezone.utc))
        if not sources:
            return []
    run_ids: list[uuid.UUID | None] = (
        [None] * len(sources) if dry_run else list(await claim(session_factory, sources, trigger))
    )
    return await process(session_factory, sources, run_ids, http=http)
