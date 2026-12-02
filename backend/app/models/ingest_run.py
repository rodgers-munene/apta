import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.owner import Owned


class IngestRun(Owned, Base):
    """One source fetched once: what came in and what happened to it."""

    __tablename__ = "ingest_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    trigger: Mapped[str] = mapped_column(String(20), nullable=False)  # schedule | api | cli
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    new: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")  # stored as queued
    rejected: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")  # stored as rejected
    duplicate: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    filtered: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    errors: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # The fetch failure, or the first few posting errors.
    error: Mapped[str | None] = mapped_column(Text)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))

    __table_args__ = (Index("ix_ingest_runs_user_id_source_started_at", "user_id", "source", "started_at"),)
