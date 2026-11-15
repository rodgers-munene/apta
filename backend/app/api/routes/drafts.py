import asyncio
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import get_session
from app.models import TailoredDraft
from app.services import drafts, pdf, render

router = APIRouter(prefix="/drafts", tags=["drafts"])


@router.get("/{draft_id}/preview", response_class=HTMLResponse)
async def preview_draft(
    draft_id: uuid.UUID,
    page_size: Literal["A4", "Letter"] | None = None,
    density: Literal["auto", "normal", "compact"] = Query(
        "auto", description="auto: normal, or compact if normal runs past one page and compact is shorter"
    ),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """The resume as HTML, rendered from the draft's (possibly edited) content
    and the CV version it was generated from. The PDF is made from this same HTML."""
    draft = await session.get(TailoredDraft, draft_id)
    if draft is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Draft {draft_id} not found")
    try:
        view = await drafts.draft_view(session, draft)
    except render.RenderError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Draft can't be rendered: {e}") from e

    size = page_size or get_settings().resume_page_size
    headers: dict[str, str] = {}
    if density == "auto":
        html, used, pages = await asyncio.to_thread(pdf.fit_to_page, view, size)
        headers = {"X-Resume-Density": used, "X-Resume-Pages": str(pages)}
    else:
        html = render.render_resume_html(view, size, density)
    return HTMLResponse(html, headers=headers)
