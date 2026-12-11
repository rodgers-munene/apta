"""Tailor one job end to end and store the result as a draft.

    claim()  (request)     queued | in_review | failed  ->  analyzing
    run()    (background)  LLM -> checks -> draft revision N+1  ->  in_review
                           any error                            ->  failed + error

`claim` is a conditional UPDATE, so two concurrent tailor requests can't both
start a run. `run` opens its own session because it outlives the request.
"""

import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DraftStatus, Job, JobStatus, MasterCV, TailoredDraft
from app.prompts.tailor import JobPosting
from app.schemas.master_cv import MasterCVData
from app.services import master_cv as cv_service
from app.core.config import get_settings
from app.services.groq_client import LLMError
from app.services.jd_clean import CleanedJD, clean_job_description
from app.services.jobs import JobConflict, fingerprint
from app.services.tailoring import (
    JSONCompleter,
    TailoringOutputError,
    TailorResult,
    generate,
    keyword_check,
)

log = logging.getLogger(__name__)

TAILORABLE = {JobStatus.queued, JobStatus.in_review, JobStatus.failed}
MAX_ERROR_LEN = 2000

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
LLMFactory = Callable[[], JSONCompleter]


class NoActiveCV(Exception):
    pass


async def claim(session: AsyncSession, job: Job) -> uuid.UUID:
    """Move the job to `analyzing`. Returns the id of the CV to tailor from."""
    cv = await cv_service.get_active(session)
    if cv is None:
        raise NoActiveCV("No active master CV. Run `python -m scripts.seed_cv` first.")
    claimed = await session.scalar(
        update(Job)
        .where(Job.id == job.id, Job.status.in_(TAILORABLE))
        .values(status=JobStatus.analyzing, error=None)
        .returning(Job.id)
    )
    if claimed is None:
        await session.rollback()
        await session.refresh(job)
        allowed = ", ".join(sorted(s.value for s in TAILORABLE))
        raise JobConflict(f"Job is {job.status.value}; tailoring needs one of: {allowed}.")
    await session.commit()
    await session.refresh(job)
    return cv.id


def describe_error(exc: Exception) -> str:
    if isinstance(exc, TailoringOutputError):
        shown = exc.problems[:5]
        more = f" (+{len(exc.problems) - 5} more)" if len(exc.problems) > 5 else ""
        msg = "Model output failed the CV checks after a repair attempt: " + "; ".join(shown) + more
    elif isinstance(exc, LLMError):
        msg = str(exc)
    else:
        msg = f"Unexpected error: {type(exc).__name__}: {exc}"
    return msg[:MAX_ERROR_LEN]


async def _save_draft(
    session: AsyncSession,
    job_id: uuid.UUID,
    cv_id: uuid.UUID,
    result: TailorResult,
    cv: MasterCVData,
    instructions: str | None,
    jd: CleanedJD,
    language: str = "en",
    job_fingerprint: str | None = None,
) -> TailoredDraft:
    # Row lock serialises revision numbering per job.
    await session.execute(select(Job.id).where(Job.id == job_id).with_for_update())
    last = await session.scalar(
        select(func.coalesce(func.max(TailoredDraft.revision), 0)).where(TailoredDraft.job_id == job_id)
    )
    await session.execute(
        update(TailoredDraft)
        .where(TailoredDraft.job_id == job_id, TailoredDraft.status == DraftStatus.draft)
        .values(status=DraftStatus.superseded)
    )
    c = result.content
    output = c.model_dump(mode="json")
    draft = TailoredDraft(
        job_id=job_id,
        master_cv_id=cv_id,
        revision=last + 1,
        model=result.model,
        prompt_version=result.prompt_version,
        ai_output=output,
        content=output,
        matched_keywords=c.matched_keywords,
        missing_keywords=c.missing_keywords,
        match_score=c.match_score,
        cover_letter=c.cover_letter,
        generation_meta={
            "attempts": result.attempts,
            "groq_key": get_settings().groq_key_source,  # "own" or "shared", for the daily budgets
            "problems_fixed": result.problems_fixed,
            "usage": {
                "prompt_tokens": result.prompt_tokens,
                "completion_tokens": result.completion_tokens,
                "latency_ms": result.latency_ms,
            },
            "keyword_check": keyword_check(c, cv),
            "warnings": result.warnings,
            "auto_fixes": result.auto_fixes,
            "instructions": instructions,
            "language": language,
            "job_description": {
                "original_chars": jd.original_chars,
                "sent_chars": len(jd.text),
                "removed_paragraphs": jd.removed_paragraphs,
                "truncated": jd.truncated,
                "fingerprint": job_fingerprint,  # services.jobs.fingerprint() when tailored
            },
        },
    )
    session.add(draft)
    await session.execute(
        update(Job).where(Job.id == job_id).values(status=JobStatus.in_review, error=None)
    )
    await session.commit()
    return draft


async def _mark_failed(session: AsyncSession, job_id: uuid.UUID, message: str) -> None:
    await session.rollback()
    await session.execute(
        update(Job).where(Job.id == job_id).values(status=JobStatus.failed, error=message)
    )
    await session.commit()


async def run(
    job_id: uuid.UUID,
    cv_id: uuid.UUID,
    *,
    instructions: str | None,
    session_factory: SessionFactory,
    llm_factory: LLMFactory,
    language: str = "en",
) -> None:
    """Background task. Never raises; failures end up on the job row."""
    async with session_factory() as session:
        try:
            job = await session.get(Job, job_id)
            cv_row = await session.get(MasterCV, cv_id)
            if job is None or cv_row is None:
                log.warning("tailor run skipped: job %s or cv %s no longer exists", job_id, cv_id)
                return
            jd = clean_job_description(job.description, get_settings().jd_max_chars)
            posting = JobPosting(
                title=job.title, company=job.company, location=job.location, description=jd.text
            )
            cv = MasterCVData.model_validate(cv_row.data)
            job_fingerprint = fingerprint(job)
            await session.commit()  # don't hold a transaction open during the LLM call

            result = await generate(llm_factory(), posting, cv, instructions=instructions, language=language)
            draft = await _save_draft(
                session, job_id, cv_id, result, cv, instructions, jd, language, job_fingerprint
            )
            log.info(
                "tailored job=%s revision=%s model=%s prompt=%s attempts=%s tokens=%s+%s latency_ms=%s warnings=%d",
                job_id, draft.revision, result.model, result.prompt_version, result.attempts,
                result.prompt_tokens, result.completion_tokens, result.latency_ms, len(result.warnings),
            )
        except Exception as exc:  # noqa: BLE001 - every failure must reach the job row
            log.exception("tailoring failed for job %s", job_id)
            try:
                await _mark_failed(session, job_id, describe_error(exc))
            except Exception:
                log.exception("could not mark job %s as failed", job_id)


async def recover_interrupted(session: AsyncSession) -> int:
    """Fail jobs left in `analyzing` by a restart (background tasks don't survive one)."""
    ids = (
        await session.scalars(
            update(Job)
            .where(Job.status == JobStatus.analyzing)
            .values(status=JobStatus.failed, error="Interrupted by a server restart; retry tailoring.")
            .returning(Job.id)
        )
    ).all()
    await session.commit()
    return len(ids)
