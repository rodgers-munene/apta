import asyncio
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import get_session
from app.models import MasterCV
from app.schemas.master_cv import MasterCVCreate, MasterCVData, MasterCVRead, MasterCVVersion
from app.services import master_cv as cv_service
from app.services import pdf, render

router = APIRouter(prefix="/cv", tags=["master-cv"])


async def _get_or_404(cv_id: uuid.UUID, session: AsyncSession) -> MasterCV:
    cv = await cv_service.get(session, cv_id)
    if cv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"CV version {cv_id} not found")
    return cv


@router.get("/active", response_model=MasterCVRead)
async def get_active_cv(session: AsyncSession = Depends(get_session)) -> MasterCV:
    """The CV version that new drafts are tailored from."""
    cv = await cv_service.get_active(session)
    if cv is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "No active CV. Create one with POST /cv or run the seed script."
        )
    return cv


@router.get("/versions", response_model=list[MasterCVVersion])
async def list_cv_versions(session: AsyncSession = Depends(get_session)) -> list[MasterCVVersion]:
    """Every CV version, newest first (summary only, no CV body), with how many drafts used it."""
    return [
        MasterCVVersion(
            id=cv.id, label=cv.label, version=cv.version, is_active=cv.is_active, created_at=cv.created_at, drafts=n
        )
        for cv, n in await cv_service.list_versions(session)
    ]


PageSizeParam = Literal["A4", "Letter"]


def _view(data: MasterCVData) -> dict:
    options = render.RenderOptions(omit_skill_groups=get_settings().resume_omit_skill_group_set)
    return render.build_view(data, render.master_content(data), options)


async def _preview(data: MasterCVData, page_size: PageSizeParam | None) -> HTMLResponse:
    size = page_size or get_settings().resume_page_size
    html, used, pages = await asyncio.to_thread(pdf.fit_to_page, _view(data), size)
    return HTMLResponse(html, headers={"X-Resume-Density": used, "X-Resume-Pages": str(pages)})


@router.post("/preview", response_class=HTMLResponse)
async def preview_unsaved_cv(data: MasterCVData, page_size: PageSizeParam | None = None) -> HTMLResponse:
    """A CV body (e.g. unsaved edits) rendered with the resume template: every role,
    project and highlight, untailored. Nothing is stored."""
    return await _preview(data, page_size)


@router.get("/{cv_id}", response_model=MasterCVRead)
async def get_cv(cv_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> MasterCV:
    """One CV version, including the full CV."""
    return await _get_or_404(cv_id, session)


@router.get("/{cv_id}/preview", response_class=HTMLResponse)
async def preview_cv(
    cv_id: uuid.UUID, page_size: PageSizeParam | None = None, session: AsyncSession = Depends(get_session)
) -> HTMLResponse:
    """The whole CV version rendered with the resume template, untailored."""
    cv = await _get_or_404(cv_id, session)
    return await _preview(MasterCVData.model_validate(cv.data), page_size)


@router.get(
    "/{cv_id}/pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}, "description": "The CV version as a PDF."}},
)
async def cv_pdf(
    cv_id: uuid.UUID,
    page_size: PageSizeParam | None = None,
    download: bool = Query(False, description="Send as an attachment instead of inline."),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """The whole CV version as a PDF, rendered on request and not stored."""
    cv = await _get_or_404(cv_id, session)
    data = MasterCVData.model_validate(cv.data)
    size = page_size or get_settings().resume_page_size
    fitted = await asyncio.to_thread(pdf.fit_layout, _view(data), size)
    body = await asyncio.to_thread(fitted.document.write_pdf)
    name = pdf.download_filename(data.basics.name, None, f"CV v{cv.version}")
    disposition = "attachment" if download else "inline"
    return Response(
        body,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'{disposition}; filename="{name}"',
            "X-Resume-Pages": str(fitted.pages),
        },
    )


@router.post("", response_model=MasterCVRead, status_code=status.HTTP_201_CREATED)
async def create_cv_version(
    payload: MasterCVCreate, session: AsyncSession = Depends(get_session)
) -> MasterCV:
    """Save a new CV version and make it the active one. The body is validated against the CV schema; highlight ids must be unique."""
    return await cv_service.create_version(
        session, payload.data, label=payload.label, activate=payload.activate
    )


@router.post("/{cv_id}/activate", response_model=MasterCVRead)
async def activate_cv_version(
    cv_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> MasterCV:
    """Make an older CV version active again. Existing drafts keep the version they were made from."""
    return await cv_service.activate(session, await _get_or_404(cv_id, session))
