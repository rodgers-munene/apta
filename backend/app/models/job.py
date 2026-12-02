import enum
import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import Date, DateTime, Enum, Index, SmallInteger, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.owner import Owned

if TYPE_CHECKING:
    from app.models.draft import TailoredDraft


class JobStatus(str, enum.Enum):
    queued = "queued"          # ingested, not yet analysed
    analyzing = "analyzing"    # LLM call in flight
    in_review = "in_review"    # draft ready for human review
    approved = "approved"      # a draft was approved, PDF available
    rejected = "rejected"      # skipped by the reviewer
    failed = "failed"          # LLM/PDF error, see `error`


class RemoteScope(str, enum.Enum):
    """Who can take the job, from where. Set by ingestion; null for jobs added by hand."""

    worldwide = "worldwide"  # remote, anywhere
    region = "region"        # remote within a region (Africa, EMEA, a timezone range)
    country = "country"      # remote, but only from named countries
    onsite = "onsite"        # on-site or hybrid
    unknown = "unknown"      # the posting doesn't say clearly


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


class Job(Owned, Base, TimestampMixin):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    company: Mapped[str] = mapped_column(String(200), nullable=False)
    location: Mapped[str | None] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(50), nullable=False, server_default="manual")
    source_url: Mapped[str | None] = mapped_column(Text)  # dedupe re-ingests (unique per user)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus, name="job_status"),
        nullable=False,
        server_default=JobStatus.queued.value,
    )
    error: Mapped[str | None] = mapped_column(Text)
    fetched_on: Mapped[date] = mapped_column(Date, nullable=False, server_default=func.current_date())

    # Ingestion (all optional; jobs added by hand leave them empty).
    external_id: Mapped[str | None] = mapped_column(String(200))  # the source's own id
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    employment_type: Mapped[str | None] = mapped_column(String(30))  # full_time, contract, part_time, ...
    remote_scope: Mapped[RemoteScope | None] = mapped_column(Enum(RemoteScope, name="remote_scope"))
    # Where the job came from: source details, the search that found it, raw location text.
    ingest_meta: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"), default=dict
    )
    # Pre-filter score 0-100 from ingestion (details in ingest_meta.score); null for jobs added by hand.
    prefilter_score: Mapped[int | None] = mapped_column(SmallInteger)
    # Normalised "company|title", to spot one role posted on several boards (see services.jobs.dedupe_key).
    dedupe_key: Mapped[str | None] = mapped_column(String(500))

    drafts: Mapped[list["TailoredDraft"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="TailoredDraft.revision"
    )

    __table_args__ = (
        # Dashboard queue: "today's jobs by status", newest first.
        Index("ix_jobs_fetched_on_status", "fetched_on", "status"),
        Index("ix_jobs_dedupe_key", "dedupe_key"),
        UniqueConstraint("user_id", "source_url", name="uq_jobs_user_id_source_url"),
        UniqueConstraint("user_id", "source", "external_id", name="uq_jobs_user_id_source_external_id"),
    )
