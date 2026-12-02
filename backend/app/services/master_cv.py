import uuid

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.owner import user_lock
from app.models import MasterCV, TailoredDraft
from app.schemas.master_cv import MasterCVData

# Serialises version allocation so two concurrent saves can't both pick N+1.
_VERSION_LOCK_KEY = 0x4D43_5601  # arbitrary constant; the lock is per user (app.db.owner.user_lock)


async def get_active(session: AsyncSession) -> MasterCV | None:
    return await session.scalar(select(MasterCV).where(MasterCV.is_active))


async def get(session: AsyncSession, cv_id: uuid.UUID) -> MasterCV | None:
    return await session.get(MasterCV, cv_id)


async def list_versions(session: AsyncSession) -> list[tuple[MasterCV, int]]:
    """Every version, newest first, with how many drafts were made from it."""
    counts = (
        select(TailoredDraft.master_cv_id, func.count().label("n"))
        .group_by(TailoredDraft.master_cv_id)
        .subquery()
    )
    rows = await session.execute(
        select(MasterCV, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.master_cv_id == MasterCV.id)
        .order_by(MasterCV.version.desc())
    )
    return [(cv, n) for cv, n in rows.all()]


async def _deactivate_all(session: AsyncSession) -> None:
    await session.execute(
        update(MasterCV).where(MasterCV.is_active).values(is_active=False)
    )


async def create_version(
    session: AsyncSession, data: MasterCVData, *, label: str = "Default", activate: bool = True
) -> MasterCV:
    """Insert version N+1. Previous versions are never modified, except is_active."""
    await user_lock(session, _VERSION_LOCK_KEY)
    next_version = (await session.scalar(select(func.max(MasterCV.version))) or 0) + 1

    if activate:
        # Must run before the insert: the partial unique index allows one active row.
        await _deactivate_all(session)

    cv = MasterCV(
        label=label,
        version=next_version,
        is_active=activate,
        data=data.model_dump(mode="json"),
    )
    session.add(cv)
    await session.commit()
    await session.refresh(cv)
    return cv


async def activate(session: AsyncSession, cv: MasterCV) -> MasterCV:
    """Make an existing version the active one (e.g. roll back to an older CV)."""
    if not cv.is_active:
        await _deactivate_all(session)
        cv.is_active = True
        await session.commit()
        await session.refresh(cv)
    return cv
