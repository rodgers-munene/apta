import uuid

from sqlalchemy import Boolean, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class MasterCV(Base, TimestampMixin):
    """Versioned master CV.

    `data` holds the full nested document (see app.schemas.master_cv.MasterCVData).
    Rows are append-only: editing the CV inserts a new version and flips
    `is_active`, so every TailoredDraft keeps pointing at the exact CV it was
    generated from.
    """

    __tablename__ = "master_cvs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    label: Mapped[str] = mapped_column(String(120), nullable=False, default="Default")
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    data: Mapped[dict] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        Index("uq_master_cvs_version", "version", unique=True),
        # At most one active CV.
        Index(
            "uq_master_cvs_single_active",
            "is_active",
            unique=True,
            postgresql_where=text("is_active"),
        ),
        # Containment queries, e.g. data @> '{"skills":[{"keywords":["Kafka"]}]}'
        Index("ix_master_cvs_data_gin", "data", postgresql_using="gin",
              postgresql_ops={"data": "jsonb_path_ops"}),
    )
