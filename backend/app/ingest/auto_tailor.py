"""Tailor the best new jobs automatically after a scheduled ingest (AUTO_TAILOR_TOP_N, default 0 = off).

Up to N jobs per local day, so the morning run takes the best of the night's postings and
later runs only top up if fewer than N were found. Only `queued` jobs from ingestion that
were never tailored qualify, best pre-filter score first. Rejected jobs are never sent to Groq.

Groq's free tier limits tokens per day as well as per minute. Before each job, the tokens
used by the last 24 hours' drafts plus a cautious estimate for this one must fit under
GROQ_DAILY_TOKEN_LIMIT, otherwise auto-tailoring stops for this run. Jobs run one at a time,
a minute apart when GROQ_TPM_LIMIT is set, so they don't trip the per-minute limit either.
"""

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import Integer, func, select

from app.core.config import get_settings
from app.models import Job, JobStatus, TailoredDraft
from app.services import pipeline
from app.services.pipeline import LLMFactory, SessionFactory

log = logging.getLogger(__name__)

# A tailor call plus its repair attempt can take two prompts' worth; without history, assume this.
DEFAULT_JOB_TOKENS = 9000
PAUSE_S = 60.0


def _usage_tokens():
    usage = TailoredDraft.generation_meta["usage"]
    return func.coalesce(usage["prompt_tokens"].astext.cast(Integer), 0) + func.coalesce(
        usage["completion_tokens"].astext.cast(Integer), 0
    )


async def tokens_last_24h(session, now: datetime) -> int:
    return int(
        await session.scalar(
            select(func.coalesce(func.sum(_usage_tokens()), 0)).where(
                TailoredDraft.created_at >= now - timedelta(hours=24)
            )
        )
        or 0
    )


async def estimate_job_tokens(session) -> int:
    """1.5x the average of the last 20 drafts (repairs and longer postings happen), or a default."""
    recent = (
        select(_usage_tokens().label("t")).order_by(TailoredDraft.created_at.desc()).limit(20).subquery()
    )
    avg = await session.scalar(select(func.avg(recent.c.t)))
    return max(DEFAULT_JOB_TOKENS, int(float(avg or 0) * 1.5))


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
            if s.groq_daily_token_limit:
                used, need = await tokens_last_24h(session, now), await estimate_job_tokens(session)
                if used + need > s.groq_daily_token_limit:
                    log.info(
                        "auto-tailor: stopping, %d tokens used in 24 h + ~%d for the next job would pass "
                        "GROQ_DAILY_TOKEN_LIMIT=%d", used, need, s.groq_daily_token_limit,
                    )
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
