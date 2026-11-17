"""Fetch -> normalise -> filter -> dedupe -> insert, with one `ingest_runs` row per source.

A run has two steps, like tailoring: `claim` (fast, in the request: refuses when another
run is in progress and records the runs as started) and `process` (slow, in the
background or the worker: fetches and writes). `dry_run` does the same checks and
writes nothing.
"""

import asyncio
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Literal

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.config import get_settings
from app.ingest.base import RawPosting, Source
from app.models import IngestRun, Job
from app.services.jd_clean import html_to_text
from app.services.jobs import dedupe_key, normalize_url
from app.services.pipeline import SessionFactory

log = logging.getLogger(__name__)

Trigger = Literal["schedule", "api", "cli"]
Outcome = Literal["new", "duplicate", "filtered", "error"]

# Postgres advisory lock id for "an ingest run is being claimed" (any constant works).
_CLAIM_LOCK = 0x41707461  # "Apta"
# A run unfinished for this long is assumed dead (process killed) and no longer blocks.
STALE_AFTER = timedelta(minutes=30)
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
    """Column values for a new job. Raises ValueError for a posting that can't be a job."""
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
        "remote_scope": raw.remote_scope,
        "ingest_meta": meta,
        "dedupe_key": dedupe_key(company, title),
    }


def filter_reason(values: dict, now: datetime) -> str | None:
    """Why a posting is skipped before it reaches the queue, or None to keep it.

    Day 16 only drops stale postings; the matching filters come on Day 19.
    """
    posted = values["posted_at"]
    max_age = timedelta(days=get_settings().ingest_max_age_days)
    if posted and now - posted > max_age:
        return f"posted {(now - posted).days} days ago (limit {max_age.days})"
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
    other = await session.scalar(
        select(Job.source).where(Job.dedupe_key == values["dedupe_key"], Job.created_at >= since).limit(1)
    )
    if other is not None:
        return f"same company and title as a job from {other} in the last {get_settings().ingest_dedupe_days} days"
    return None


# --- claim & process -------------------------------------------------------------------


async def claim(session_factory: SessionFactory, sources: Sequence[Source], trigger: Trigger) -> list[uuid.UUID]:
    """Record a run per source as started. Raises IngestBusy if another run hasn't finished."""
    now = datetime.now(timezone.utc)
    async with session_factory() as session:
        # Serialise claims, so two requests can't both see "nothing running".
        await session.execute(select(func.pg_advisory_xact_lock(_CLAIM_LOCK)))
        await session.execute(
            update(IngestRun)
            .where(IngestRun.finished_at.is_(None), IngestRun.started_at < now - STALE_AFTER)
            .values(finished_at=now, error="interrupted (the process stopped before the run finished)")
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


async def _process_one(
    session_factory: SessionFactory, src: Source, http: httpx.AsyncClient, run_id: uuid.UUID | None
) -> SourceReport:
    report = SourceReport(source=src.name, run_id=run_id)
    try:
        raws = await _fetch(src, http)
    except Exception as e:
        report.error = f"{type(e).__name__}: {e}"[:1000]
        raws = []
    report.fetched = len(raws)

    now = datetime.now(timezone.utc)
    seen_urls: set[str] = set()
    seen_keys: set[str] = set()
    async with session_factory() as session:
        for raw in raws:
            try:
                values = to_job_values(raw, src.name)
            except Exception as e:
                report.results.append(PostingResult(raw.title, raw.company, raw.url, "error", str(e)))
                continue
            res = PostingResult(values["title"], values["company"], values["source_url"], "new")
            report.results.append(res)
            if reason := filter_reason(values, now):
                res.outcome, res.reason = "filtered", reason
                continue
            if values["source_url"] in seen_urls or values["dedupe_key"] in seen_keys:
                res.outcome, res.reason = "duplicate", "listed twice in this fetch"
                continue
            if reason := await _duplicate_reason(session, values, now):
                res.outcome, res.reason = "duplicate", reason
                continue
            seen_keys.add(values["dedupe_key"])
            if values["source_url"]:
                seen_urls.add(values["source_url"])
            if run_id is None:
                continue  # dry run: would be new
            job_id = await session.scalar(
                insert(Job).values(**values).on_conflict_do_nothing().returning(Job.id)
            )
            if job_id is None:  # another insert won the race on a unique column
                res.outcome, res.reason = "duplicate", "already saved"
            else:
                res.job_id = job_id

        if run_id is not None:
            problems = [f"{r.title}: {r.reason}" for r in report.results if r.outcome == "error"][:5]
            await session.execute(
                update(IngestRun)
                .where(IngestRun.id == run_id)
                .values(
                    finished_at=func.now(),
                    fetched=report.fetched,
                    new=report.count("new"),
                    duplicate=report.count("duplicate"),
                    filtered=report.count("filtered"),
                    errors=report.errors,
                    error=report.error or ("; ".join(problems) or None),
                    ok=report.error is None,
                )
            )
        await session.commit()

    log.info(
        "ingest %s%s: fetched=%d new=%d duplicate=%d filtered=%d errors=%d%s",
        src.name, " (dry run)" if run_id is None else "", report.fetched, report.count("new"),
        report.count("duplicate"), report.count("filtered"), report.errors,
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
    settings = get_settings()
    own = http is None
    http = http or httpx.AsyncClient(
        timeout=settings.ingest_http_timeout_s, follow_redirects=True, headers={"User-Agent": USER_AGENT}
    )
    reports = []
    try:
        for src, run_id in zip(sources, run_ids, strict=True):
            try:
                reports.append(await _process_one(session_factory, src, http, run_id))
            except Exception as e:  # a bug or DB error in one source: record it and move on
                log.exception("ingest %s crashed", src.name)
                report = SourceReport(source=src.name, run_id=run_id, error=f"{type(e).__name__}: {e}"[:1000])
                reports.append(report)
                if run_id is not None:
                    async with session_factory() as session:
                        await session.execute(
                            update(IngestRun).where(IngestRun.id == run_id)
                            .values(finished_at=func.now(), errors=1, error=report.error, ok=False)
                        )
                        await session.commit()
    finally:
        if own:
            await http.aclose()
    return reports


async def run(
    session_factory: SessionFactory,
    sources: Sequence[Source],
    *,
    trigger: Trigger,
    dry_run: bool = False,
    http: httpx.AsyncClient | None = None,
) -> list[SourceReport]:
    """Claim and process in one go (the CLI and the worker). Dry runs record nothing."""
    run_ids: list[uuid.UUID | None] = (
        [None] * len(sources) if dry_run else list(await claim(session_factory, sources, trigger))
    )
    return await process(session_factory, sources, run_ids, http=http)
