from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session_factory
from app.core.config import get_settings
from app.db.session import get_session
from app.ingest import runner
from app.ingest.base import Source
from app.ingest.sources import REGISTRY, UnknownSource, get_source
from app.models import IngestRun
from app.schemas.ingest import IngestRunRead, IngestRunRequest, IngestSourceInfo, IngestStarted
from app.services import settings_store
from app.services.pipeline import SessionFactory

router = APIRouter(prefix="/ingest", tags=["ingest"])


@router.get("/sources", response_model=list[IngestSourceInfo])
async def list_sources(session: AsyncSession = Depends(get_session)) -> list[IngestSourceInfo]:
    """Every source Apta can fetch from, and whether the schedule runs it."""
    await settings_store.refresh(session)
    scheduled = set(get_settings().ingest_source_list)
    return [
        IngestSourceInfo(name=name, description=factory().description, scheduled=name in scheduled)
        for name, factory in sorted(REGISTRY.items())
    ]


@router.get("/runs", response_model=list[IngestRunRead])
async def list_runs(
    source: str | None = None,
    limit: int = Query(20, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
) -> list[IngestRun]:
    """Recent runs, newest first: what each source fetched and what happened to it."""
    stmt = select(IngestRun).order_by(IngestRun.started_at.desc()).limit(limit)
    if source:
        stmt = stmt.where(IngestRun.source == source)
    return list((await session.scalars(stmt)).all())


@router.post(
    "/run",
    response_model=IngestStarted,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        409: {"description": "Another ingest run is still in progress."},
        422: {"description": "An unknown source, or no sources given and none scheduled."},
    },
)
async def run_now(
    background: BackgroundTasks,
    payload: IngestRunRequest | None = None,
    session_factory: SessionFactory = Depends(get_session_factory),
) -> IngestStarted:
    """Fetch now instead of waiting for the schedule. Returns at once; poll GET /ingest/runs."""
    await settings_store.refresh_with(session_factory)
    names = (payload.sources if payload and payload.sources else None) or get_settings().ingest_source_list
    if not names:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "No sources given and none scheduled. Pass {\"sources\": [...]} or turn a source on in Settings.",
        )
    try:
        sources: list[Source] = [get_source(n) for n in dict.fromkeys(names)]
    except UnknownSource as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from e
    try:
        run_ids = await runner.claim(session_factory, sources, "api")
    except runner.IngestBusy as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    background.add_task(runner.process, session_factory, sources, run_ids)
    return IngestStarted(sources=[s.name for s in sources], run_ids=run_ids)
