import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import get_session
from app.models import MasterCV, TailoredDraft
from app.schemas.master_cv import MasterCVData
from app.schemas.tailoring import TailoredContent
from app.services import render

router = APIRouter(prefix="/drafts", tags=["drafts"])


@router.get("/{draft_id}/preview", response_class=HTMLResponse)
async def preview_draft(
    draft_id: uuid.UUID,
    page_size: Literal["A4", "Letter"] | None = None,
    density: Literal["auto", "normal", "compact"] = Query(
        "auto", description="auto: normal, or compact if normal runs past one page"
    ),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """The resume as HTML, rendered from the draft's (possibly edited) content
    and the CV version it was generated from."""
    draft = await session.get(TailoredDraft, draft_id)
    if draft is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Draft {draft_id} not found")
    cv_row = await session.get(MasterCV, draft.master_cv_id)
    settings = get_settings()
    try:
        cv = MasterCVData.model_validate(cv_row.data)
        content = TailoredContent.model_validate(draft.content)
        view = render.build_view(
            cv, content, render.RenderOptions(omit_skill_groups=settings.resume_omit_skill_group_set)
        )
    except (ValidationError, render.RenderError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Draft can't be rendered: {e}") from e

    size = page_size or settings.resume_page_size
    headers: dict[str, str] = {}
    if density == "auto":
        html, used, pages = render.fit_to_page(view, size)
        headers = {"X-Resume-Density": used, "X-Resume-Pages": str(pages)}
    else:
        html = render.render_resume_html(view, size, density)
    return HTMLResponse(html, headers=headers)
