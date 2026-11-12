import enum
import uuid
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import Date, Enum, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.draft import TailoredDraft


class JobStatus(str, enum.Enum):
    queued = "queued"          # ingested, not yet analysed
    analyzing = "analyzing"    # LLM call in flight
    in_review = "in_review"    # draft ready for human review
    approved = "approved"      # a draft was approved, PDF available
    rejected = "rejected"      # skipped by the reviewer
    failed = "failed"          # LLM/PDF error, see `error`


# Status changes a reviewer may make by hand (PATCH /jobs/{id}). The others
# (queued -> analyzing -> in_review -> approved) are made only by the pipeline.
MANUAL_TRANSITIONS: dict[JobStatus, set[JobStatus]] = {
    JobStatus.queued: {JobStatus.rejected},
    JobStatus.in_review: {JobStatus.rejected},
    JobStatus.failed: {JobStatus.queued, JobStatus.rejected},
    JobStatus.rejected: {JobStatus.queued},
    JobStatus.analyzing: set(),
    JobStatus.approved: set(),
}

# While the LLM is running or a PDF is approved, the posting must not change underneath it.
LOCKED_STATUSES = {JobStatus.analyzing, JobStatus.approved}


class Job(Base, TimestampMixin):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    company: Mapped[str] = mapped_column(String(200), nullable=False)
    location: Mapped[str | None] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(50), nullable=False, server_default="manual")
    source_url: Mapped[str | None] = mapped_column(Text, unique=True)  # dedupe re-ingests
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus, name="job_status"),
        nullable=False,
        server_default=JobStatus.queued.value,
    )
    error: Mapped[str | None] = mapped_column(Text)
    fetched_on: Mapped[date] = mapped_column(Date, nullable=False, server_default=func.current_date())

    drafts: Mapped[list["TailoredDraft"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="TailoredDraft.revision"
    )

    __table_args__ = (
        # Dashboard queue: "today's jobs by status", newest first.
        Index("ix_jobs_fetched_on_status", "fetched_on", "status"),
    )
