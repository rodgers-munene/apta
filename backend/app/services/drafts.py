"""Draft lifecycle: read, edit, approve, and the resume/PDF made from a draft.

    draft (editable) --approve--> approved (locked, PDF on disk, job approved)
    draft --regenerate--> superseded  (pipeline.py)
    approved --reopen--> superseded, plus a copy as revision N+1 in `draft` (job back to in_review)

Reviewer edits replace `content` wholesale. Only problems that would break the
resume or its evidence trail are rejected (an unknown role/project or an unknown
cited highlight); the tailoring fact and style checks are re-run on every read
and shown as advisory `checks`, because the reviewer has the final say.
"""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import DraftStatus, Job, JobStatus, MasterCV, TailoredDraft
from app.prompts.tailor import JobPosting, allowed_skills
from app.schemas.draft import DraftChecks, DraftRead, DraftSummary, PdfInfo
from app.schemas.master_cv import MasterCVData
from app.schemas.tailoring import TailoredContent
from app.services import pdf, render
from app.services.jobs import fingerprint
from app.services.tailoring import check_against_cv, style_warnings


class DraftConflict(Exception):
    """The draft or its job is in a state that doesn't allow this."""


class DraftEditError(Exception):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass
class DraftContext:
    draft: TailoredDraft
    job: Job
    cv: MasterCVData


async def context(session: AsyncSession, draft: TailoredDraft) -> DraftContext:
    job = await session.get(Job, draft.job_id)
    cv_row = await session.get(MasterCV, draft.master_cv_id)
    return DraftContext(draft, job, MasterCVData.model_validate(cv_row.data))


# --- reading -------------------------------------------------------------------

async def list_for_job(session: AsyncSession, job_id: uuid.UUID) -> list[TailoredDraft]:
    """Newest revision first."""
    rows = await session.scalars(
        select(TailoredDraft).where(TailoredDraft.job_id == job_id).order_by(TailoredDraft.revision.desc())
    )
    return list(rows)


def summary(draft: TailoredDraft) -> DraftSummary:
    return DraftSummary.model_validate(draft, from_attributes=True).model_copy(
        update={"edited": draft.content != draft.ai_output}
    )


def _posting(job: Job) -> JobPosting:
    return JobPosting(title=job.title, company=job.company, location=job.location, description=job.description)


def checks(content: TailoredContent, cv: MasterCVData, job: Job) -> DraftChecks:
    posting = _posting(job)
    facts = check_against_cv(content, cv, posting)
    known = {s.lower() for s in allowed_skills(cv)} | {a.keyword.strip().lower() for a in content.added_keywords}
    if extra := [s for s in content.skills_to_emphasize if s.strip().lower() not in known]:
        facts.append(f"skills_to_emphasize: {extra} are not skills in the CV")
    return DraftChecks(facts=facts, style=style_warnings(content, posting, cv))


def job_changed(draft: TailoredDraft, job: Job) -> bool:
    """The job's title, company, location or description changed after this draft was tailored.

    Drafts from before the fingerprint was stored can't tell, and say no."""
    tailored = ((draft.generation_meta or {}).get("job_description") or {}).get("fingerprint")
    return bool(tailored) and tailored != fingerprint(job)


def pdf_info(draft: TailoredDraft) -> PdfInfo | None:
    meta = draft.generation_meta.get("pdf")
    if draft.status is not DraftStatus.approved or not meta:
        return None
    return PdfInfo(url=f"/drafts/{draft.id}/pdf", **meta)


async def read(session: AsyncSession, draft: TailoredDraft) -> DraftRead:
    ctx = await context(session, draft)
    content = TailoredContent.model_validate(draft.content)
    base = summary(draft).model_dump()
    return DraftRead(
        **base,
        master_cv_id=draft.master_cv_id,
        matched_keywords=draft.matched_keywords,
        missing_keywords=draft.missing_keywords,
        content=content,
        ai_output=TailoredContent.model_validate(draft.ai_output),
        generation_meta=draft.generation_meta,
        checks=checks(content, ctx.cv, ctx.job),
        pdf=pdf_info(draft),
        job_changed=job_changed(draft, ctx.job),
    )


# --- editing -------------------------------------------------------------------

def edit_errors(content: TailoredContent, cv: MasterCVData) -> list[str]:
    """Problems that would break the resume or the link from a bullet to its evidence."""
    errors: list[str] = []
    sections = {
        "experience": {e.id: {h.id for h in e.highlights} for e in cv.experience},
        "projects": {p.id: {h.id for h in p.highlights} for p in cv.projects},
    }
    for kind, known in sections.items():
        seen: set[str] = set()
        for section in getattr(content, kind):
            if section.ref_id not in known:
                errors.append(f"{kind}: ref_id '{section.ref_id}' is not a {kind} id in the CV")
                continue
            if section.ref_id in seen:
                errors.append(f"{kind}: '{section.ref_id}' appears more than once")
            seen.add(section.ref_id)
            for i, bullet in enumerate(section.bullets):
                if bad := [s for s in bullet.source_ids if s not in known[section.ref_id]]:
                    errors.append(
                        f"{kind} '{section.ref_id}' bullet {i + 1}: source_ids {bad} are not highlights "
                        f"of '{section.ref_id}' (allowed: {', '.join(sorted(known[section.ref_id]))})"
                    )
    return errors


def _require_editable(draft: TailoredDraft) -> None:
    if draft.status is not DraftStatus.draft:
        raise DraftConflict(f"Draft is {draft.status.value}; only a draft in status 'draft' can be changed.")


async def update_content(session: AsyncSession, draft: TailoredDraft, content: TailoredContent) -> TailoredDraft:
    _require_editable(draft)
    ctx = await context(session, draft)
    if errors := edit_errors(content, ctx.cv):
        raise DraftEditError(errors)

    # Lock the row and re-check: an approval or regeneration may have landed meanwhile.
    await session.refresh(draft, with_for_update=True)
    try:
        _require_editable(draft)
    except DraftConflict:
        await session.rollback()
        raise
    draft.content = content.model_dump(mode="json")
    draft.cover_letter = content.cover_letter
    await session.commit()
    await session.refresh(draft)
    return draft


# --- resume and PDF ------------------------------------------------------------

async def draft_view(session: AsyncSession, draft: TailoredDraft) -> dict:
    """View model from the draft's content and the CV version it was made from.

    Raises render.RenderError if the two don't fit together (e.g. an edit that
    left an unknown ref_id, or content that no longer validates).
    """
    cv_row = await session.get(MasterCV, draft.master_cv_id)
    try:
        cv = MasterCVData.model_validate(cv_row.data)
        content = TailoredContent.model_validate(draft.content)
    except ValidationError as e:
        raise render.RenderError(str(e)) from e
    options = render.RenderOptions(
        omit_skill_groups=get_settings().resume_omit_skill_group_set,
        language=draft_language(draft),
    )
    return render.build_view(cv, content, options)


def draft_language(draft: TailoredDraft) -> render.Language:
    """The language the draft was written in; drafts from before the option are English."""
    lang = (draft.generation_meta or {}).get("language")
    return lang if lang in render.LANGUAGES else "en"


async def render_draft_pdf(
    session: AsyncSession, draft: TailoredDraft, page_size: render.PageSize | None = None
) -> pdf.PdfResult:
    """Write storage/pdfs/{job_id}/r{revision}.pdf for this draft.

    Overwrites an earlier render of the same revision. Doesn't change the draft
    row; approve() records the result.
    """
    job = await session.get(Job, draft.job_id)
    view = await draft_view(session, draft)
    return await asyncio.to_thread(  # WeasyPrint is CPU-bound; keep the event loop free
        pdf.write_resume_pdf,
        view,
        pdf.storage_path(job.user_id, job.id, draft.revision),
        filename=pdf.download_filename(view["name"], job.company, job.title),
        page_size=page_size or get_settings().resume_page_size,
        keywords=draft.content.get("matched_keywords") or [],  # the reviewer may have edited them
    )


async def approve(session: AsyncSession, draft: TailoredDraft) -> TailoredDraft:
    """Render the PDF, then lock the draft and move the job to `approved`.

    Raises DraftConflict (wrong state) or render.RenderError (draft can't be rendered).
    """
    _require_editable(draft)
    job = await session.get(Job, draft.job_id)
    if job.status is not JobStatus.in_review:
        raise DraftConflict(f"Job is {job.status.value}; a draft can be approved only while the job is in_review.")

    result = await render_draft_pdf(session, draft)

    # Re-check under a lock on the job: a regeneration or another approval may have started.
    await session.refresh(job, with_for_update=True)
    await session.refresh(draft)
    if draft.status is not DraftStatus.draft or job.status is not JobStatus.in_review:
        # Build the message first: rollback expires both rows.
        message = f"Draft is {draft.status.value} and job is {job.status.value}; it changed while the PDF was rendering."
        await session.rollback()
        raise DraftConflict(message)
    now = datetime.now(UTC)
    draft.status = DraftStatus.approved
    draft.approved_at = now
    draft.pdf_path = str(result.path.relative_to(pdf.storage_dir()))
    draft.generation_meta = {
        **draft.generation_meta,
        "pdf": {
            "filename": result.filename,
            "pages": result.pages,
            "density": result.density,
            "page_size": result.page_size,
            "warnings": result.warnings,
            "rendered_at": now.isoformat(),
        },
    }
    job.status = JobStatus.approved
    job.error = None
    try:
        await session.commit()
    except IntegrityError as e:  # uq_tailored_drafts_one_approved
        await session.rollback()
        raise DraftConflict("Another draft of this job is already approved.") from e
    await session.refresh(draft)
    return draft


async def reopen(session: AsyncSession, draft: TailoredDraft) -> TailoredDraft:
    """Unlock an approved draft for more changes: copy it to revision N+1 in `draft`,
    mark the approved one superseded and move the job back to `in_review`.

    The approved revision keeps its content and PDF file, and an application that was
    recorded keeps the PDF copy it pinned, so what was sent stays on record. Approving
    the new revision renders a new PDF. Raises DraftConflict unless the draft and its
    job are both approved.
    """
    job = await session.get(Job, draft.job_id)
    # Lock the job (serialises revision numbers with tailoring), then re-check both rows.
    await session.refresh(job, with_for_update=True)
    await session.refresh(draft)
    if draft.status is not DraftStatus.approved or job.status is not JobStatus.approved:
        message = (
            f"Draft is {draft.status.value} and job is {job.status.value}; only an approved draft of an "
            "approved job can be reopened."
        )
        await session.rollback()  # expires both rows, so the message is built first
        raise DraftConflict(message)
    last = await session.scalar(select(func.max(TailoredDraft.revision)).where(TailoredDraft.job_id == job.id))
    meta = {k: v for k, v in draft.generation_meta.items() if k != "pdf"}
    copy = TailoredDraft(
        job_id=job.id,
        master_cv_id=draft.master_cv_id,
        revision=last + 1,
        model=draft.model,
        prompt_version=draft.prompt_version,
        ai_output=draft.ai_output,
        content=draft.content,
        matched_keywords=draft.matched_keywords,
        missing_keywords=draft.missing_keywords,
        match_score=draft.match_score,
        cover_letter=draft.cover_letter,
        generation_meta={**meta, "reopened_from": draft.revision},
    )
    draft.status = DraftStatus.superseded
    job.status = JobStatus.in_review
    job.error = None
    session.add(copy)
    await session.commit()
    await session.refresh(copy)
    await session.refresh(draft)  # updated_at is set by the database
    return copy


async def pdf_file(session: AsyncSession, draft: TailoredDraft) -> tuple[Path, str]:
    """(path, download filename) of an approved draft's PDF.

    If the file is gone (e.g. the storage volume was reset) it is rendered again:
    approved content and its CV version are locked, so the result is the same.
    """
    if draft.status is not DraftStatus.approved or not draft.pdf_path:
        raise DraftConflict(f"Draft is {draft.status.value}; approve it to get a PDF.")
    meta = draft.generation_meta.get("pdf") or {}
    path = pdf.storage_dir() / draft.pdf_path
    if not path.is_file():
        result = await render_draft_pdf(session, draft, meta.get("page_size"))
        path = result.path
        meta = {**meta, "filename": meta.get("filename") or result.filename}
    return path, meta.get("filename") or path.name
