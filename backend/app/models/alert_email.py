import uuid
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AlertEmail(Base):
    """A job alert email the `alerts` source has read, so it is never read twice.

    Keyed on the Message-ID header (stable across IMAP folders and UIDVALIDITY changes).
    Nothing personal is kept: no subject, recipient or body.
    """

    __tablename__ = "alert_emails"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    message_id: Mapped[str] = mapped_column(String(500), nullable=False, unique=True)
    board: Mapped[str] = mapped_column(String(50), nullable=False)  # the parser that read it
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    postings: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # Set when the parser found no jobs or failed on part of it: a sign the layout changed.
    note: Mapped[str | None] = mapped_column(Text)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
