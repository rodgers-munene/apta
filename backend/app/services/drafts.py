"""Turn a draft row into a resume: its view model, and its PDF on disk."""

import asyncio

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Job, MasterCV, TailoredDraft
from app.schemas.master_cv import MasterCVData
from app.schemas.tailoring import TailoredContent
from app.services import pdf, render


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
    options = render.RenderOptions(omit_skill_groups=get_settings().resume_omit_skill_group_set)
    return render.build_view(cv, content, options)


async def render_draft_pdf(
    session: AsyncSession, draft: TailoredDraft, page_size: render.PageSize | None = None
) -> pdf.PdfResult:
    """Write storage/pdfs/{job_id}/r{revision}.pdf for this draft.

    Overwrites an earlier render of the same revision. Doesn't change the draft
    row; approving (which records pdf_path) is the caller's job.
    """
    job = await session.get(Job, draft.job_id)
    view = await draft_view(session, draft)
    return await asyncio.to_thread(  # WeasyPrint is CPU-bound; keep the event loop free
        pdf.write_resume_pdf,
        view,
        pdf.storage_path(job.id, draft.revision),
        filename=pdf.download_filename(view["name"], job.company, job.title),
        page_size=page_size or get_settings().resume_page_size,
    )
