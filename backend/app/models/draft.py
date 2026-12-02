import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.owner import Owned

if TYPE_CHECKING:
    from app.models.job import Job
    from app.models.master_cv import MasterCV


class DraftStatus(str, enum.Enum):
    draft = "draft"            # editable
    approved = "approved"      # locked, PDF rendered
    superseded = "superseded"  # replaced by a regeneration


class TailoredDraft(Owned, Base, TimestampMixin):
    """One LLM generation for a job. Regenerating inserts revision N+1.

    - `ai_output` is the raw structured LLM response; never mutated.
    - `content` starts as a copy of `ai_output` and holds the reviewer's edits.
      The PDF is rendered from `content`.
    Both follow app.schemas.tailoring.TailoredContent.
    """

    __tablename__ = "tailored_drafts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    master_cv_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("master_cvs.id", ondelete="RESTRICT"), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[DraftStatus] = mapped_column(
        Enum(DraftStatus, name="draft_status"),
        nullable=False,
        server_default=DraftStatus.draft.value,
    )

    model: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(20), nullable=False)

    ai_output: Mapped[dict] = mapped_column(JSONB, nullable=False)
    content: Mapped[dict] = mapped_column(JSONB, nullable=False)

    # Denormalised from ai_output for filtering/sorting the queue without JSON ops.
    matched_keywords: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default="{}"
    )
    missing_keywords: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default="{}"
    )
    match_score: Mapped[int | None] = mapped_column(SmallInteger)
    cover_letter: Mapped[str | None] = mapped_column(Text)

    # How the draft was produced: attempts, repaired problems, token usage,
    # reviewer instructions, keyword cross-check flags. Informational only.
    generation_meta: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )

    pdf_path: Mapped[str | None] = mapped_column(Text)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    job: Mapped["Job"] = relationship(back_populates="drafts")
    master_cv: Mapped["MasterCV"] = relationship()

    __table_args__ = (
        UniqueConstraint("job_id", "revision", name="uq_tailored_drafts_job_revision"),
        CheckConstraint("match_score BETWEEN 0 AND 100", name="match_score_range"),
        # Only one approved draft per job.
        Index(
            "uq_tailored_drafts_one_approved",
            "job_id",
            unique=True,
            postgresql_where=text("status = 'approved'"),
        ),
    )
