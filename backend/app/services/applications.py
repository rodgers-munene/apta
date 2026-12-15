"""Applications: what happens to a job after its resume is approved.

An application is created for an `approved` job. It pins the approved draft and
copies its PDF to storage/pdfs/{user_id}/{job_id}/applied-r{revision}.pdf, so what was sent
stays fixed. If the draft is reopened and approved again, repin() moves the
application to the new revision (you sent the corrected PDF). Every status change is an ApplicationEvent with the date it happened.
"""

import asyncio
import hashlib
import shutil
import uuid
from datetime import UTC, date, datetime, time, timedelta, timezone
from pathlib import Path

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.models import DraftStatus, Job, JobStatus, TailoredDraft
from app.models.application import (
    CLOSED_STATUSES,
    TRANSITIONS,
    Application,
    ApplicationEvent,
    ApplicationStatus,
)
from app.schemas.application import ApplicationCounts, ApplicationCreate, ApplicationSort, ApplicationUpdate, StatusChange
from app.schemas.job import SortOrder
from app.services import drafts, pdf

# A client clock a little ahead of the server's isn't "the future".
_CLOCK_SLACK = timedelta(minutes=5)


class ApplicationConflict(Exception):
    """The request doesn't fit the application's (or job's) current state."""


class InvalidDate(ValueError):
    """A date out of order or in the future."""


def _tz() -> timezone:
    return timezone(timedelta(hours=get_settings().ingest_utc_offset_hours))


def today() -> date:
    """Today where you are (the schedule's UTC offset), for follow-ups and date filters."""
    return datetime.now(_tz()).date()


def _start_of(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=_tz())


def _when(at: datetime | None, now: datetime) -> datetime:
    if at is None:
        return now
    if at.tzinfo is None:  # a bare time is local time
        at = at.replace(tzinfo=_tz())
    if at > now + _CLOCK_SLACK:
        raise InvalidDate("That date is in the future.")
    return at


def follow_up_due(app: Application, on: date | None = None) -> bool:
    return app.follow_up_on is not None and app.status not in CLOSED_STATUSES and app.follow_up_on <= (on or today())


def _load() -> Select:
    return select(Application).options(selectinload(Application.job), selectinload(Application.events))


async def get(session: AsyncSession, application_id: uuid.UUID) -> Application | None:
    return (await session.execute(_load().where(Application.id == application_id))).scalar_one_or_none()


async def get_for_job(session: AsyncSession, job_id: uuid.UUID) -> Application | None:
    return (await session.execute(_load().where(Application.job_id == job_id))).scalar_one_or_none()


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _pin(src: Path, dest: Path) -> str:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.tmp")
    shutil.copyfile(src, tmp)
    tmp.replace(dest)
    return _sha256(dest)


async def create(session: AsyncSession, job: Job, data: ApplicationCreate) -> Application:
    """Record that you applied for `job`, pinning its approved draft and PDF.

    Raises ApplicationConflict (job not approved, or already applied) or InvalidDate.
    """
    if job.status is JobStatus.approved and await get_for_job(session, job.id) is not None:
        raise ApplicationConflict("This job already has an application.")
    draft = await _approved_draft(session, job)

    now = datetime.now(UTC)
    applied_at = _when(data.applied_at, now)
    src, filename = await drafts.pdf_file(session, draft)  # re-rendered if the file went missing
    rel = Path(str(job.user_id)) / str(job.id) / f"applied-r{draft.revision}.pdf"
    sha = await asyncio.to_thread(_pin, src, pdf.storage_dir() / rel)

    app = Application(
        job_id=job.id,
        draft_id=draft.id,
        revision=draft.revision,
        pdf_path=str(rel),
        pdf_sha256=sha,
        pdf_filename=filename,
        status=ApplicationStatus.applied,
        applied_at=applied_at,
        status_changed_at=applied_at,
        channel=data.channel or None,
        applied_url=str(data.applied_url) if data.applied_url else None,
        notes=data.notes,
        follow_up_on=data.follow_up_on,
        events=[ApplicationEvent(status=ApplicationStatus.applied, at=applied_at)],
    )
    session.add(app)
    await session.commit()
    return await get(session, app.id)


async def _approved_draft(session: AsyncSession, job: Job) -> TailoredDraft:
    if job.status is not JobStatus.approved:
        raise ApplicationConflict(f"Job is {job.status.value}; approve a draft before recording the application.")
    draft = (
        await session.execute(
            select(TailoredDraft).where(TailoredDraft.job_id == job.id, TailoredDraft.status == DraftStatus.approved)
        )
    ).scalar_one_or_none()
    if draft is None:
        raise ApplicationConflict("Job has no approved draft.")
    return draft


async def repin(session: AsyncSession, app: Application) -> Application:
    """Point the application at the job's current approved draft and pin a copy of its PDF.

    For a draft reopened and approved again after you applied, e.g. when you sent the
    corrected resume. The earlier pinned copy is removed. Raises ApplicationConflict when
    the job isn't approved or the application already has this revision.
    """
    job = app.job
    draft = await _approved_draft(session, job)
    if draft.id == app.draft_id:
        raise ApplicationConflict(f"The application already has r{draft.revision}'s PDF.")

    src, filename = await drafts.pdf_file(session, draft)
    rel = Path(str(job.user_id)) / str(job.id) / f"applied-r{draft.revision}.pdf"
    sha = await asyncio.to_thread(_pin, src, pdf.storage_dir() / rel)
    old = pdf.storage_dir() / app.pdf_path

    app.draft_id = draft.id
    app.revision = draft.revision
    app.pdf_path = str(rel)
    app.pdf_sha256 = sha
    app.pdf_filename = filename
    await session.commit()
    if old != pdf.storage_dir() / rel:
        old.unlink(missing_ok=True)
    return await get(session, app.id)


async def update(session: AsyncSession, app: Application, changes: ApplicationUpdate) -> Application:
    fields = changes.model_dump(exclude_unset=True)
    if "applied_at" in fields:
        if fields["applied_at"] is None:
            raise InvalidDate("applied_at can't be cleared.")
        at = _when(fields.pop("applied_at"), datetime.now(UTC))
        later = [e.at for e in app.events[1:]]
        if later and at > min(later):
            raise InvalidDate("applied_at can't be after a later status change.")
        app.applied_at = at
        app.events[0].at = at
        if len(app.events) == 1:
            app.status_changed_at = at
    if "applied_url" in fields:
        fields["applied_url"] = str(fields["applied_url"]) if fields["applied_url"] else None
    if "channel" in fields:
        fields["channel"] = fields["channel"] or None
    if "notes" in fields:
        fields["notes"] = fields["notes"] or ""
    for k, v in fields.items():
        setattr(app, k, v)
    await session.commit()
    return await get(session, app.id)


async def change_status(session: AsyncSession, app: Application, change: StatusChange) -> Application:
    """Move to `change.status`, dated `change.at`. Raises ApplicationConflict or InvalidDate."""
    if change.status not in TRANSITIONS[app.status]:
        allowed = ", ".join(sorted(s.value for s in TRANSITIONS[app.status])) or "none (undo the last change instead)"
        raise ApplicationConflict(f"Can't go from {app.status.value} to {change.status.value}; allowed: {allowed}.")
    at = _when(change.at, datetime.now(UTC))
    if at < app.status_changed_at:
        raise InvalidDate("That date is before the previous status change.")
    app.events.append(ApplicationEvent(status=change.status, at=at, note=change.note))
    app.status = change.status
    app.status_changed_at = at
    if change.status in CLOSED_STATUSES:
        app.follow_up_on = None
    elif change.follow_up_on is not None:
        app.follow_up_on = change.follow_up_on
    await session.commit()
    return await get(session, app.id)


async def undo_status(session: AsyncSession, app: Application) -> Application:
    """Drop the latest status change and go back to the one before. The first (`applied`) stays."""
    if len(app.events) < 2:
        raise ApplicationConflict("There's no status change to undo.")
    last = app.events[-1]
    app.events.remove(last)
    prev = app.events[-1]
    app.status = prev.status
    app.status_changed_at = prev.at
    await session.commit()
    return await get(session, app.id)


async def delete(session: AsyncSession, app: Application) -> None:
    """Forget the application (recorded by mistake). The job stays approved; its pinned PDF copy is removed."""
    path = pdf.storage_dir() / app.pdf_path
    await session.delete(app)
    await session.commit()
    path.unlink(missing_ok=True)


def pinned_pdf(app: Application) -> Path:
    """The PDF that was sent. Raises FileNotFoundError if the copy is gone (it is never re-rendered)."""
    path = pdf.storage_dir() / app.pdf_path
    if not path.is_file():
        raise FileNotFoundError(f"The PDF sent with this application is missing ({app.pdf_path}).")
    return path


def _filters(
    *, q: str | None, applied_from: date | None, applied_to: date | None, follow_up_due_only: bool, on: date
) -> list:
    conds = []
    if q:
        like = f"%{q}%"
        conds.append(or_(Job.title.ilike(like), Job.company.ilike(like)))
    if applied_from:
        conds.append(Application.applied_at >= _start_of(applied_from))
    if applied_to:
        conds.append(Application.applied_at < _start_of(applied_to + timedelta(days=1)))
    if follow_up_due_only:
        conds.append(_due(on))
    return conds


def _due(on: date):
    return and_(
        Application.follow_up_on.is_not(None),
        Application.follow_up_on <= on,
        Application.status.not_in(CLOSED_STATUSES),
    )


_SORT = {
    ApplicationSort.applied_at: Application.applied_at,
    ApplicationSort.status_changed_at: Application.status_changed_at,
    ApplicationSort.follow_up_on: Application.follow_up_on,
    ApplicationSort.company: func.lower(Job.company),
}


async def list_applications(
    session: AsyncSession,
    *,
    statuses: list[ApplicationStatus] | None = None,
    q: str | None = None,
    applied_from: date | None = None,
    applied_to: date | None = None,
    follow_up_due_only: bool = False,
    sort: ApplicationSort = ApplicationSort.applied_at,
    order: SortOrder = SortOrder.desc,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Application], int, ApplicationCounts]:
    on = today()
    conds = _filters(
        q=q, applied_from=applied_from, applied_to=applied_to, follow_up_due_only=follow_up_due_only, on=on
    )

    counted = (
        select(Application.status, func.count(), func.count().filter(_due(on)))
        .join(Job, Job.id == Application.job_id)
        .where(*conds)
        .group_by(Application.status)
    )
    counts = ApplicationCounts()
    for st, n, due in (await session.execute(counted)).all():
        setattr(counts, st.value, n)
        counts.total += n
        counts.follow_ups_due += due

    if statuses:
        conds.append(Application.status.in_(statuses))
    total = (
        await session.execute(select(func.count()).select_from(Application).join(Job).where(*conds))
    ).scalar_one()

    key = _SORT[sort]
    ordered = key.asc().nulls_last() if order is SortOrder.asc else key.desc().nulls_last()
    stmt = (
        select(Application)
        .join(Job, Job.id == Application.job_id)
        .options(selectinload(Application.job))
        .where(*conds)
        .order_by(ordered, Application.applied_at.desc(), Application.id)
        .limit(limit)
        .offset(offset)
    )
    rows = list((await session.execute(stmt)).scalars())
    return rows, total, counts
