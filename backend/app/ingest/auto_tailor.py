"""Tailor the best new jobs automatically after a scheduled ingest (AUTO_TAILOR_TOP_N, default 0 = off).

Up to N jobs per local day, so the morning run takes the best of the night's postings and
later runs only top up if fewer than N were found. Only `queued` jobs from ingestion that
were never tailored qualify, best pre-filter score first. Rejected jobs are never sent to Groq.

Before each job, app.services.groq_budget checks that it fits: the user's daily share when
they tailor with the shared key, and GROQ_DAILY_TOKEN_LIMIT for the key's whole day. Otherwise
auto-tailoring stops for this run. Jobs run one at a time, a minute apart when GROQ_TPM_LIMIT
is set, so they don't trip the per-minute limit either.
"""

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import Job, JobStatus, TailoredDraft
from app.services import groq_budget, pipeline
from app.services.pipeline import LLMFactory, SessionFactory

log = logging.getLogger(__name__)

PAUSE_S = 60.0


async def auto_tailor(
    session_factory: SessionFactory,
    llm_factory: LLMFactory,
    *,
    now: datetime | None = None,
    pause_s: float | None = None,
) -> list[uuid.UUID]:
    """Tailor up to the rest of today's AUTO_TAILOR_TOP_N. Returns the jobs it started."""
    s = get_settings()
    if s.auto_tailor_top_n <= 0:
        return []
    now = now or datetime.now(timezone.utc)
    today = (now + timedelta(hours=s.ingest_utc_offset_hours)).date().isoformat()
    pause = (PAUSE_S if s.groq_tpm_limit else 0.0) if pause_s is None else pause_s
    marked = Job.ingest_meta["auto_tailored_on"].astext

    async with session_factory() as session:
        done_today = await session.scalar(select(func.count(Job.id)).where(marked == today)) or 0
        room = s.auto_tailor_top_n - done_today
        if room <= 0:
            return []
        never_tailored = ~select(TailoredDraft.id).where(TailoredDraft.job_id == Job.id).exists()
        jobs = list(
            await session.scalars(
                select(Job)
                .where(
                    Job.status == JobStatus.queued,
                    Job.prefilter_score.is_not(None),
                    Job.created_at >= now - timedelta(hours=24),
                    marked.is_(None),
                    never_tailored,
                )
                .order_by(Job.prefilter_score.desc(), Job.created_at)
                .limit(room)
            )
        )

    started: list[uuid.UUID] = []
    for job in jobs:
        if started and pause:
            await asyncio.sleep(pause)
        async with session_factory() as session:
            if reason := await groq_budget.refusal(session, now, auto=True):
                log.info("auto-tailor: stopping, %s", reason)
                break
            job = await session.get(Job, job.id)
            if job is None or job.status is not JobStatus.queued:
                continue  # changed by hand since the list was read
            job.ingest_meta = {**job.ingest_meta, "auto_tailored_on": today}
            await session.commit()
            try:
                cv_id = await pipeline.claim(session, job)
            except (pipeline.NoActiveCV, pipeline.JobConflict) as e:
                log.warning("auto-tailor: %s", e)
                if isinstance(e, pipeline.NoActiveCV):
                    break
                continue
        log.info("auto-tailor: job %s (pre-filter score %s)", job.id, job.prefilter_score)
        await pipeline.run(
            job.id, cv_id, instructions=None, session_factory=session_factory, llm_factory=llm_factory
        )
        started.append(job.id)
    return started
