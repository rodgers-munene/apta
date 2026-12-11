import asyncio
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import get_session
from app.models import TailoredDraft
from app.schemas.draft import DraftRead
from app.schemas.tailoring import TailoredContent
from app.services import drafts, pdf, render

router = APIRouter(prefix="/drafts", tags=["drafts"])

CONFLICT = {409: {"description": "The draft (or its job) is not in a state that allows this."}}
UNRENDERABLE = {422: {"description": "The draft can't be rendered against its CV."}}


async def _get_or_404(session: AsyncSession, draft_id: uuid.UUID) -> TailoredDraft:
    draft = await session.get(TailoredDraft, draft_id)
    if draft is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Draft {draft_id} not found")
    return draft


@router.get("/{draft_id}", response_model=DraftRead)
async def get_draft(draft_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> DraftRead:
    """One draft: the editable `content`, the model's original `ai_output`, how it was
    generated, the fact/style `checks` re-run on the current content, and the PDF once approved."""
    return await drafts.read(session, await _get_or_404(session, draft_id))


@router.patch(
    "/{draft_id}/content",
    response_model=DraftRead,
    responses={
        **CONFLICT,
        422: {"description": "Invalid content, or it cites a role, project or highlight that isn't in the CV."},
    },
)
async def update_draft_content(
    draft_id: uuid.UUID, payload: TailoredContent, session: AsyncSession = Depends(get_session)
) -> DraftRead:
    """Replace the draft's content with your edited version (send the whole object,
    e.g. the `content` from GET with your changes). Only while the draft is `draft`.

    Every `ref_id` must be a role/project in the draft's CV and every `source_ids`
    entry a highlight of that role/project. Other checks are returned in `checks`
    and don't block the edit."""
    draft = await _get_or_404(session, draft_id)
    try:
        draft = await drafts.update_content(session, draft, payload)
    except drafts.DraftConflict as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    except drafts.DraftEditError as e:
        detail = [{"loc": "body", "msg": msg, "type": "cv_reference"} for msg in e.errors]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail) from e
    return await drafts.read(session, draft)


@router.post("/{draft_id}/approve", response_model=DraftRead, responses={**CONFLICT, **UNRENDERABLE})
async def approve_draft(draft_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> DraftRead:
    """Render the PDF, lock the draft and move the job to `approved`.

    Needs the draft in `draft` and the job in `in_review`. The response's `pdf`
    has the download URL, page count and any page-length warnings."""
    draft = await _get_or_404(session, draft_id)
    try:
        draft = await drafts.approve(session, draft)
    except drafts.DraftConflict as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    except render.RenderError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Draft can't be rendered: {e}") from e
    return await drafts.read(session, draft)


@router.post("/{draft_id}/reopen", response_model=DraftRead, status_code=status.HTTP_201_CREATED, responses=CONFLICT)
async def reopen_draft(draft_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> DraftRead:
    """Make an approved draft editable again, to fix something after approving it.

    Copies it to a new revision in `draft` (returned), marks the approved one
    `superseded` and moves the job back to `in_review`, where its details can be
    edited and it can be regenerated. Approve the new revision for a new PDF. An
    application already recorded keeps the PDF it was sent with."""
    draft = await _get_or_404(session, draft_id)
    try:
        draft = await drafts.reopen(session, draft)
    except drafts.DraftConflict as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    return await drafts.read(session, draft)


@router.get(
    "/{draft_id}/pdf",
    response_class=FileResponse,
    responses={200: {"content": {"application/pdf": {}}, "description": "The resume PDF."}, **CONFLICT},
)
async def download_pdf(
    draft_id: uuid.UUID,
    inline: bool = Query(False, description="Show in the browser (e.g. an iframe) instead of downloading."),
    session: AsyncSession = Depends(get_session),
) -> FileResponse:
    """The approved draft's resume PDF, named `Name_Company_Role.pdf`."""
    draft = await _get_or_404(session, draft_id)
    try:
        path, filename = await drafts.pdf_file(session, draft)
    except drafts.DraftConflict as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=filename,
        content_disposition_type="inline" if inline else "attachment",
    )


@router.get(
    "/{draft_id}/cover-letter",
    response_class=PlainTextResponse,
    responses={200: {"content": {"text/plain": {}}, "description": "The cover letter."}},
)
async def get_cover_letter(
    draft_id: uuid.UUID,
    download: bool = Query(False, description="Send as a .txt attachment."),
    session: AsyncSession = Depends(get_session),
) -> PlainTextResponse:
    """The cover letter from the draft's content (including your edits), as plain text."""
    draft = await _get_or_404(session, draft_id)
    letter = str(draft.content.get("cover_letter") or "").strip() + "\n"
    headers = {}
    if download:
        ctx = await drafts.context(session, draft)
        name = pdf.download_filename(ctx.cv.basics.name, ctx.job.company, ctx.job.title)
        headers["Content-Disposition"] = f'attachment; filename="{name.removesuffix(".pdf")}_Cover-Letter.txt"'
    return PlainTextResponse(letter, headers=headers)


@router.get("/{draft_id}/preview", response_class=HTMLResponse, responses=UNRENDERABLE)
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
    draft = await _get_or_404(session, draft_id)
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
