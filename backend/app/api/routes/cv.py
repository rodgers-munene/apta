import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.models import MasterCV
from app.schemas.master_cv import MasterCVCreate, MasterCVRead, MasterCVSummary
from app.services import master_cv as cv_service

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


@router.get("/versions", response_model=list[MasterCVSummary])
async def list_cv_versions(session: AsyncSession = Depends(get_session)) -> list[MasterCV]:
    """Every CV version, newest first (summary only, no CV body)."""
    return await cv_service.list_versions(session)


@router.get("/{cv_id}", response_model=MasterCVRead)
async def get_cv(cv_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> MasterCV:
    """One CV version, including the full CV."""
    return await _get_or_404(cv_id, session)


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
