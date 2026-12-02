import enum
import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import Date, DateTime, Enum, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.owner import Owned

if TYPE_CHECKING:
    from app.models.draft import TailoredDraft
    from app.models.job import Job


class ApplicationStatus(str, enum.Enum):
    """Where an application stands. It starts at `applied`, once the job is `approved`."""

    applied = "applied"
    interviewing = "interviewing"
    offer = "offer"
    rejected = "rejected"    # by the company
    withdrawn = "withdrawn"  # by you, including declining an offer


# Status changes POST /applications/{id}/status allows. A mistake is undone with
# DELETE /applications/{id}/status/last, not by moving backwards.
TRANSITIONS: dict[ApplicationStatus, set[ApplicationStatus]] = {
    ApplicationStatus.applied: {
        ApplicationStatus.interviewing, ApplicationStatus.offer, ApplicationStatus.rejected,
        ApplicationStatus.withdrawn,
    },
    ApplicationStatus.interviewing: {ApplicationStatus.offer, ApplicationStatus.rejected, ApplicationStatus.withdrawn},
    ApplicationStatus.offer: {ApplicationStatus.rejected, ApplicationStatus.withdrawn},
    ApplicationStatus.rejected: set(),
    ApplicationStatus.withdrawn: set(),
}

# No follow-up is due once an application has ended.
CLOSED_STATUSES = {ApplicationStatus.rejected, ApplicationStatus.withdrawn}


class Application(Owned, Base, TimestampMixin):
    """Your application for one approved job, with the resume that was sent.

    `draft_id`, `revision` and `pdf_path` pin what was sent: the PDF is copied at
    apply time, so a later re-render (new template, missing file) can't change it.
    """

    __tablename__ = "applications"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    draft_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tailored_drafts.id", ondelete="CASCADE"), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    pdf_path: Mapped[str] = mapped_column(Text, nullable=False)  # relative to the PDF storage dir
    pdf_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    pdf_filename: Mapped[str] = mapped_column(String(200), nullable=False)

    status: Mapped[ApplicationStatus] = mapped_column(
        Enum(ApplicationStatus, name="application_status"),
        nullable=False,
        server_default=ApplicationStatus.applied.value,
    )
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    channel: Mapped[str | None] = mapped_column(String(100))  # where: company site, LinkedIn, email, ...
    applied_url: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    follow_up_on: Mapped[date | None] = mapped_column(Date)

    job: Mapped["Job"] = relationship()
    draft: Mapped["TailoredDraft"] = relationship()
    events: Mapped[list["ApplicationEvent"]] = relationship(
        back_populates="application", cascade="all, delete-orphan",
        order_by="(ApplicationEvent.at, ApplicationEvent.created_at)",
    )

    __table_args__ = (
        Index("ix_applications_status", "status"),
        Index("ix_applications_follow_up_on", "follow_up_on"),
    )


class ApplicationEvent(Base):
    """One dated status change. The first event of every application is `applied`."""

    __tablename__ = "application_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[ApplicationStatus] = mapped_column(
        Enum(ApplicationStatus, name="application_status"), nullable=False
    )
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)  # when it happened
    note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()"), nullable=False
    )

    application: Mapped[Application] = relationship(back_populates="events")

    __table_args__ = (Index("ix_application_events_application_id", "application_id", "at"),)
