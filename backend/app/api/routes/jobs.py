import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_llm_factory, get_session_factory
from app.db.session import get_session
from app.models import JobStatus
from app.schemas.draft import DraftSummary
from app.schemas.job import (
    JobBulkCreate,
    JobBulkResult,
    JobCreate,
    JobListItem,
    JobPage,
    JobRead,
    JobSort,
    JobSourceCount,
    JobUpdate,
    SortOrder,
    TailorRequest,
)
from app.services import drafts as draft_service
from app.services import jobs as job_service
from app.services import groq_budget, pipeline
from app.services.jobs import JobConflict, JobRow

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _strings(value: object) -> list[str]:
    return [str(v) for v in value] if isinstance(value, list) else []


def _build[T: JobListItem](schema: type[T], row: JobRow) -> T:
    meta = row.job.ingest_meta or {}
    score = meta.get("score")
    return schema.model_validate(row.job, from_attributes=True).model_copy(
        update={
            "match_score": row.match_score,
            "revision_count": row.revision_count,
            "prefilter_why": _strings(score.get("why")) if isinstance(score, dict) else [],
            "rejected_because": _strings(meta.get("rejected_because")),
        }
    )


def _read(row: JobRow) -> JobRead:
    return _build(JobRead, row)


def _list_item(row: JobRow) -> JobListItem:
    return _build(JobListItem, row)


async def _row_or_404(session: AsyncSession, job_id: uuid.UUID) -> JobRow:
    row = await job_service.get_row(session, job_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Job {job_id} not found")
    return row


@router.get("", response_model=JobPage)
async def list_jobs(
    status_: list[JobStatus] | None = Query(None, alias="status", description="Repeat to filter by several."),
    fetched_on: date | None = None,
    q: str | None = Query(None, min_length=1, description="Case-insensitive match on title or company."),
    source: list[str] | None = Query(None, description="Repeat to filter by several (see GET /jobs/sources)."),
    new_within_hours: int | None = Query(
        None, ge=1, le=24 * 30, description="Only jobs added in the last N hours (24 = new since yesterday)."
    ),
    sort: JobSort = JobSort.fetched_on,
    order: SortOrder = SortOrder.desc,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> JobPage:
    """The job queue without descriptions. Filter by status, date, source, age or text (`q`), sort by date, company or a score, and page with limit/offset."""
    rows, total = await job_service.list_jobs(
        session, statuses=status_, fetched_on=fetched_on, q=q, sources=source, new_within_hours=new_within_hours,
        sort=sort, order=order, limit=limit, offset=offset,
    )
    return JobPage(items=[_list_item(r) for r in rows], total=total, limit=limit, offset=offset)


@router.get("/sources", response_model=list[JobSourceCount])
async def list_job_sources(session: AsyncSession = Depends(get_session)) -> list[JobSourceCount]:
    """Every source that has jobs, with how many, for the queue's source filter."""
    return [JobSourceCount(source=s, count=n) for s, n in await job_service.source_counts(session)]


@router.post(
    "",
    response_model=JobRead,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"description": "A job with this source_url already exists; it is returned unchanged."}},
)
async def create_job(
    payload: JobCreate, response: Response, session: AsyncSession = Depends(get_session)
) -> JobRead:
    """Add one job by hand. If the source URL is already known, the existing job is returned with 200 instead of 201."""
    job_id, created = await job_service.create(session, payload)
    if not created:
        response.status_code = status.HTTP_200_OK
    return _read(await _row_or_404(session, job_id))


@router.post("/bulk", response_model=JobBulkResult, status_code=status.HTTP_201_CREATED)
async def create_jobs_bulk(
    payload: JobBulkCreate, session: AsyncSession = Depends(get_session)
) -> JobBulkResult:
    """Add many jobs at once; duplicates (same source URL) are reported, not re-created."""
    created, existing = await job_service.create_many(session, payload.jobs)
    return JobBulkResult(created=created, existing=existing)


@router.get("/{job_id}", response_model=JobRead)
async def get_job(job_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> JobRead:
    """One job, including the full description, its match score and how many drafts it has."""
    return _read(await _row_or_404(session, job_id))


@router.get("/{job_id}/drafts", response_model=list[DraftSummary], tags=["drafts"])
async def list_job_drafts(job_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> list[DraftSummary]:
    """Every draft (revision) of a job, newest first. Fetch one with GET /drafts/{draft_id}."""
    await _row_or_404(session, job_id)
    return [draft_service.summary(d) for d in await draft_service.list_for_job(session, job_id)]


@router.patch("/{job_id}", response_model=JobRead)
async def update_job(
    job_id: uuid.UUID, payload: JobUpdate, session: AsyncSession = Depends(get_session)
) -> JobRead:
    """Change a job's status (e.g. reject or requeue). Only valid transitions are allowed."""
    row = await _row_or_404(session, job_id)
    try:
        await job_service.update(session, row.job, payload)
    except JobConflict as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    return _read(await _row_or_404(session, job_id))


@router.post(
    "/{job_id}/tailor",
    response_model=JobRead,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        409: {"description": "Job is not in a tailorable state, or no active CV."},
        429: {"description": "The user's daily share of the shared Groq key is used up."},
    },
)
async def tailor_job(
    job_id: uuid.UUID,
    background: BackgroundTasks,
    payload: TailorRequest | None = None,
    session: AsyncSession = Depends(get_session),
    session_factory: pipeline.SessionFactory = Depends(get_session_factory),
    llm_factory: pipeline.LLMFactory = Depends(get_llm_factory),
) -> JobRead:
    """Start (or redo) tailoring. Returns at once with the job in `analyzing`;
    poll the job until it is `in_review` or `failed`."""
    row = await _row_or_404(session, job_id)
    if reason := await groq_budget.refusal(session, datetime.now(timezone.utc), auto=False):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, reason)
    try:
        cv_id = await pipeline.claim(session, row.job)
    except (JobConflict, pipeline.NoActiveCV) as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    response = _read(row)
    instructions = ((payload.instructions or "").strip() if payload else "") or None
    language = payload.language if payload else "en"
    background.add_task(
        pipeline.run, job_id, cv_id,
        instructions=instructions, language=language, session_factory=session_factory, llm_factory=llm_factory,
    )
    return response
