import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import Select, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.models import DraftStatus, Job, JobStatus, TailoredDraft
from app.models.job import LOCKED_STATUSES, MANUAL_TRANSITIONS
from app.schemas.job import JobCreate, JobSort, JobUpdate, SortOrder

# Query params that only track where a click came from; dropping them lets the
# same posting shared via different links dedupe to one row. Params that
# identify the job (gh_jid, currentJobId, ...) are kept.
_TRACKING_PARAMS = {"gclid", "fbclid", "trk", "trackingid", "refid", "ref", "src", "source"}


def normalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    ]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, urlencode(query), ""))


_COMPANY_SUFFIXES = {
    "inc", "incorporated", "ltd", "limited", "llc", "plc", "gmbh", "corp", "corporation",
    "co", "company", "sa", "ag", "bv", "pty", "group", "holdings",
}
# Words that say where or how, not what: "Software Engineer (Remote)" is the same role.
_TITLE_NOISE = {
    "remote", "hybrid", "onsite", "on", "site", "worldwide", "anywhere", "fully",
    "full", "time", "fulltime", "permanent", "contract", "m", "f", "d", "x", "w",
}
_WORD = re.compile(r"[a-z0-9+#]+")


def fingerprint(job: Job) -> str:
    """Hash of what tailoring reads from a job, so a draft can tell the job was edited after it."""
    parts = [job.title, job.company, job.location or "", job.description]
    return hashlib.sha256("\x1f".join(p.strip() for p in parts).encode()).hexdigest()[:16]


def dedupe_key(company: str, title: str) -> str:
    """Normalised "company|title" for spotting one role posted on several boards.

    Only ingestion matches on it; jobs added by hand are matched by URL alone.
    """
    words = [w for w in _WORD.findall(company.lower()) if w not in _COMPANY_SUFFIXES]
    title_words = [w for w in _WORD.findall(title.lower()) if w not in _TITLE_NOISE]
    return f"{' '.join(words)}|{' '.join(title_words)}"[:500]


def same_role(key_a: str, key_b: str) -> bool:
    """Two dedupe keys for one role: same title, and one company name starts the other.

    Boards name companies differently: "M-Kopa" / "M-KOPA Solar", "African Management
    Institute" / "... (AMI)". The shorter name must be a whole-word prefix of 4+ letters,
    so "AB" never matches "AB InBev".
    """
    company_a, _, title_a = key_a.partition("|")
    company_b, _, title_b = key_b.partition("|")
    if title_a != title_b or not title_a:
        return False
    short, long = sorted((company_a.split(), company_b.split()), key=len)
    return bool(short) and len("".join(short)) >= 4 and long[: len(short)] == short


class JobConflict(Exception):
    """A requested change is not allowed in the job's current state."""


@dataclass
class JobRow:
    job: Job
    match_score: int | None
    revision_count: int


def _with_draft_stats(stmt: Select) -> Select:
    latest_score = (
        select(TailoredDraft.match_score)
        .where(TailoredDraft.job_id == Job.id, TailoredDraft.status != DraftStatus.superseded)
        .order_by(TailoredDraft.revision.desc())
        .limit(1)
        .correlate(Job)
        .scalar_subquery()
    )
    revision_count = (
        select(func.count(TailoredDraft.id))
        .where(TailoredDraft.job_id == Job.id)
        .correlate(Job)
        .scalar_subquery()
    )
    return stmt.add_columns(latest_score.label("match_score"), revision_count.label("revision_count"))


async def get_row(session: AsyncSession, job_id: uuid.UUID) -> JobRow | None:
    row = (await session.execute(_with_draft_stats(select(Job).where(Job.id == job_id)))).first()
    return JobRow(*row) if row else None


async def source_counts(session: AsyncSession) -> list[tuple[str, int]]:
    """Every source that has jobs, most jobs first."""
    n = func.count(Job.id)
    rows = await session.execute(select(Job.source, n).group_by(Job.source).order_by(n.desc(), Job.source))
    return [(src, count) for src, count in rows.all()]


async def list_jobs(
    session: AsyncSession,
    *,
    statuses: list[JobStatus] | None = None,
    fetched_on: date | None = None,
    q: str | None = None,
    sources: list[str] | None = None,
    new_within_hours: int | None = None,
    now: datetime | None = None,
    sort: JobSort = JobSort.fetched_on,
    order: SortOrder = SortOrder.desc,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[JobRow], int]:
    filters = []
    if statuses:
        filters.append(Job.status.in_(statuses))
    if fetched_on:
        filters.append(Job.fetched_on == fetched_on)
    if q:
        pattern = f"%{q}%"
        filters.append(or_(Job.title.ilike(pattern), Job.company.ilike(pattern)))
    if sources:
        filters.append(Job.source.in_(sources))
    if new_within_hours:
        since = (now or datetime.now(timezone.utc)) - timedelta(hours=new_within_hours)
        filters.append(Job.created_at >= since)

    total = await session.scalar(select(func.count(Job.id)).where(*filters)) or 0

    stmt = _with_draft_stats(select(Job).options(defer(Job.description)).where(*filters))
    sort_col = {
        JobSort.fetched_on: Job.fetched_on,
        JobSort.created_at: Job.created_at,
        JobSort.company: func.lower(Job.company),
        JobSort.match_score: stmt.selected_columns.match_score,
        JobSort.prefilter_score: Job.prefilter_score,
    }[sort]
    primary = sort_col.asc() if order is SortOrder.asc else sort_col.desc()
    stmt = stmt.order_by(primary.nulls_last(), Job.created_at.desc(), Job.id).limit(limit).offset(offset)

    rows = (await session.execute(stmt)).all()
    return [JobRow(*r) for r in rows], total


async def _insert_or_get(session: AsyncSession, data: JobCreate) -> tuple[uuid.UUID, bool]:
    values = data.model_dump(exclude_none=True, exclude={"source_url"})
    values["dedupe_key"] = dedupe_key(data.company, data.title)
    url = normalize_url(str(data.source_url)) if data.source_url else None
    if url is None:
        job_id = await session.scalar(insert(Job).values(**values).returning(Job.id))
        return job_id, True

    job_id = await session.scalar(
        insert(Job)
        .values(**values, source_url=url)
        .on_conflict_do_nothing(index_elements=[Job.user_id, Job.source_url])
        .returning(Job.id)
    )
    if job_id is not None:
        return job_id, True
    return await session.scalar(select(Job.id).where(Job.source_url == url)), False


async def create(session: AsyncSession, data: JobCreate) -> tuple[uuid.UUID, bool]:
    """Returns (job id, created). An already-ingested source_url returns the existing job."""
    result = await _insert_or_get(session, data)
    await session.commit()
    return result


async def create_many(
    session: AsyncSession, items: list[JobCreate]
) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
    created: list[uuid.UUID] = []
    existing: list[uuid.UUID] = []
    for item in items:
        job_id, is_new = await _insert_or_get(session, item)
        (created if is_new else existing).append(job_id)
    await session.commit()
    return created, existing


async def update(session: AsyncSession, job: Job, changes: JobUpdate) -> Job:
    fields = changes.model_dump(exclude_unset=True)
    new_status = fields.pop("status", None)

    if fields and job.status in LOCKED_STATUSES:
        raise JobConflict(f"Job is {job.status.value}; its details can't be edited.")
    if new_status is not None and new_status != job.status:
        if new_status not in MANUAL_TRANSITIONS[job.status]:
            allowed = sorted(s.value for s in MANUAL_TRANSITIONS[job.status]) or ["none"]
            raise JobConflict(
                f"Can't change status from {job.status.value} to {new_status.value}. "
                f"Allowed: {', '.join(allowed)}."
            )
        job.status = new_status
        if new_status is JobStatus.queued:
            job.error = None

    for key, value in fields.items():
        setattr(job, key, value)
    if "description" in fields and (job.ingest_meta or {}).get("needs_description"):
        # The real description was pasted over an ingested snippet (alert emails, JobIndex blurbs).
        job.ingest_meta = {k: v for k, v in job.ingest_meta.items() if k != "needs_description"}
    await session.commit()
    return job
