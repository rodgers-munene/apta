import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.models import Job
from app.models.application import TRANSITIONS, Application, ApplicationStatus
from app.schemas.application import (
    ApplicationCreate,
    ApplicationEventRead,
    ApplicationListItem,
    ApplicationPage,
    ApplicationRead,
    ApplicationSort,
    ApplicationUpdate,
    StatusChange,
)
from app.schemas.job import SortOrder
from app.services import applications as service
from app.services import drafts as draft_service
from app.services.applications import ApplicationConflict, InvalidDate

router = APIRouter(tags=["applications"])

CONFLICT = {409: {"description": "The application (or its job) is not in a state that allows this."}}
BAD_DATE = {422: {"description": "A date is in the future or out of order with the status changes."}}


def _item_fields(app: Application) -> dict:
    job = app.job
    return dict(
        id=app.id, job_id=app.job_id, title=job.title, company=job.company, location=job.location,
        source_url=job.source_url, status=app.status, applied_at=app.applied_at,
        status_changed_at=app.status_changed_at, channel=app.channel, applied_url=app.applied_url,
        notes=app.notes, follow_up_on=app.follow_up_on, follow_up_due=service.follow_up_due(app),
        revision=app.revision, updated_at=app.updated_at,
    )


def _read(app: Application) -> ApplicationRead:
    return ApplicationRead(
        **_item_fields(app),
        draft_id=app.draft_id,
        pdf_url=f"/applications/{app.id}/pdf",
        pdf_filename=app.pdf_filename,
        pdf_sha256=app.pdf_sha256,
        next_statuses=sorted(TRANSITIONS[app.status], key=list(ApplicationStatus).index),
        can_undo=len(app.events) > 1,
        events=[ApplicationEventRead.model_validate(e) for e in app.events],
        created_at=app.created_at,
    )


async def _get_or_404(session: AsyncSession, application_id: uuid.UUID) -> Application:
    app = await service.get(session, application_id)
    if app is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Application {application_id} not found")
    return app


async def _job_or_404(session: AsyncSession, job_id: uuid.UUID) -> Job:
    job = await session.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Job {job_id} not found")
    return job


@router.post(
    "/jobs/{job_id}/application",
    response_model=ApplicationRead,
    status_code=status.HTTP_201_CREATED,
    responses={**CONFLICT, **BAD_DATE},
)
async def create_application(
    job_id: uuid.UUID, payload: ApplicationCreate | None = None, session: AsyncSession = Depends(get_session)
) -> ApplicationRead:
    """Record that you applied for an `approved` job. Its approved draft and PDF are pinned as what was sent."""
    job = await _job_or_404(session, job_id)
    try:
        app = await service.create(session, job, payload or ApplicationCreate())
    except (ApplicationConflict, draft_service.DraftConflict) as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    except InvalidDate as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from e
    return _read(app)


@router.get("/jobs/{job_id}/application", response_model=ApplicationRead)
async def get_job_application(job_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> ApplicationRead:
    """The job's application; 404 if you haven't recorded one."""
    await _job_or_404(session, job_id)
    app = await service.get_for_job(session, job_id)
    if app is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Job {job_id} has no application")
    return _read(app)


@router.get("/applications", response_model=ApplicationPage)
async def list_applications(
    status_: list[ApplicationStatus] | None = Query(None, alias="status", description="Repeat to filter by several."),
    q: str | None = Query(None, min_length=1, description="Case-insensitive match on title or company."),
    applied_from: date | None = Query(None, description="Applied on or after this day (your local time)."),
    applied_to: date | None = Query(None, description="Applied on or before this day (your local time)."),
    follow_up_due: bool = Query(False, description="Only open applications with a follow-up today or earlier."),
    sort: ApplicationSort = ApplicationSort.applied_at,
    order: SortOrder = SortOrder.desc,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> ApplicationPage:
    """Your applications, with counts by status. The counts use every filter except `status`."""
    rows, total, counts = await service.list_applications(
        session, statuses=status_, q=q, applied_from=applied_from, applied_to=applied_to,
        follow_up_due_only=follow_up_due, sort=sort, order=order, limit=limit, offset=offset,
    )
    return ApplicationPage(
        items=[ApplicationListItem(**_item_fields(a)) for a in rows],
        total=total, limit=limit, offset=offset, counts=counts,
    )


@router.get("/applications/{application_id}", response_model=ApplicationRead)
async def get_application(application_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> ApplicationRead:
    """One application with its dated status history."""
    return _read(await _get_or_404(session, application_id))


@router.patch("/applications/{application_id}", response_model=ApplicationRead, responses=BAD_DATE)
async def update_application(
    application_id: uuid.UUID, payload: ApplicationUpdate, session: AsyncSession = Depends(get_session)
) -> ApplicationRead:
    """Change where or when you applied, the notes, or the follow-up date. Status changes use .../status."""
    app = await _get_or_404(session, application_id)
    try:
        return _read(await service.update(session, app, payload))
    except InvalidDate as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from e


@router.post("/applications/{application_id}/status", response_model=ApplicationRead, responses={**CONFLICT, **BAD_DATE})
async def change_status(
    application_id: uuid.UUID, payload: StatusChange, session: AsyncSession = Depends(get_session)
) -> ApplicationRead:
    """Move the application on (applied → interviewing → offer, or rejected / withdrawn), dated."""
    app = await _get_or_404(session, application_id)
    try:
        return _read(await service.change_status(session, app, payload))
    except ApplicationConflict as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    except InvalidDate as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from e


@router.delete("/applications/{application_id}/status/last", response_model=ApplicationRead, responses=CONFLICT)
async def undo_status(application_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> ApplicationRead:
    """Undo the latest status change. The first one (`applied`) can't be undone; delete the application instead."""
    app = await _get_or_404(session, application_id)
    try:
        return _read(await service.undo_status(session, app))
    except ApplicationConflict as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e


@router.delete("/applications/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_application(application_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> Response:
    """Forget an application recorded by mistake. The job stays approved."""
    await service.delete(session, await _get_or_404(session, application_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/applications/{application_id}/repin", response_model=ApplicationRead, responses=CONFLICT)
async def repin_pdf(application_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> ApplicationRead:
    """Pin the job's current approved revision as what was sent, replacing the earlier copy.

    Use it after reopening and approving the draft again, when you sent the new PDF.
    409 if the job isn't approved or the application already has that revision.
    """
    app = await _get_or_404(session, application_id)
    try:
        return _read(await service.repin(session, app))
    except (ApplicationConflict, draft_service.DraftConflict) as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e


@router.get(
    "/applications/{application_id}/pdf",
    response_class=FileResponse,
    responses={200: {"content": {"application/pdf": {}}, "description": "The resume PDF that was sent."},
               410: {"description": "The pinned copy is missing."}},
)
async def download_pdf(
    application_id: uuid.UUID,
    inline: bool = Query(False, description="Show in the browser instead of downloading."),
    session: AsyncSession = Depends(get_session),
) -> FileResponse:
    """The exact PDF pinned when you applied (never re-rendered)."""
    app = await _get_or_404(session, application_id)
    try:
        path = service.pinned_pdf(app)
    except FileNotFoundError as e:
        raise HTTPException(status.HTTP_410_GONE, str(e)) from e
    return FileResponse(
        path, media_type="application/pdf", filename=app.pdf_filename,
        content_disposition_type="inline" if inline else "attachment",
    )
