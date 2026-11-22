import uuid
from datetime import date, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from app.models.application import ApplicationStatus

_strip = ConfigDict(str_strip_whitespace=True)


class ApplicationCreate(BaseModel):
    """Record that you applied. The job's approved draft and its PDF are pinned as what was sent."""

    model_config = _strip

    applied_at: datetime | None = Field(None, description="When you applied; defaults to now. Not in the future.")
    channel: str | None = Field(None, max_length=100, description="Where: company site, LinkedIn, email, ...")
    applied_url: HttpUrl | None = None
    notes: str = ""
    follow_up_on: date | None = None


class ApplicationUpdate(BaseModel):
    """Partial update. Only fields present in the request are applied; send null to clear one."""

    model_config = _strip

    applied_at: datetime | None = None
    channel: str | None = Field(None, max_length=100)
    applied_url: HttpUrl | None = None
    notes: str | None = None
    follow_up_on: date | None = None


class StatusChange(BaseModel):
    model_config = _strip

    status: ApplicationStatus
    at: datetime | None = Field(
        None, description="When it happened; defaults to now. Not before the previous change, not in the future."
    )
    note: str = ""
    follow_up_on: date | None = Field(
        None, description="Set the next follow-up too. Moving to rejected or withdrawn clears it."
    )


class ApplicationEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: ApplicationStatus
    at: datetime
    note: str


class ApplicationListItem(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID
    title: str
    company: str
    location: str | None
    source_url: str | None
    status: ApplicationStatus
    applied_at: datetime
    status_changed_at: datetime
    channel: str | None
    applied_url: str | None
    notes: str
    follow_up_on: date | None
    follow_up_due: bool = Field(description="A follow-up date today or earlier on an application still open.")
    revision: int = Field(description="The draft revision that was sent.")
    updated_at: datetime


class ApplicationRead(ApplicationListItem):
    draft_id: uuid.UUID
    pdf_url: str
    pdf_filename: str
    pdf_sha256: str
    next_statuses: list[ApplicationStatus] = Field(description="Statuses POST .../status accepts from here.")
    can_undo: bool = Field(description="Whether DELETE .../status/last has a change to undo.")
    events: list[ApplicationEventRead]
    created_at: datetime


class ApplicationCounts(BaseModel):
    """Counts over the page's filters except `status`, so every chip shows its number."""

    applied: int = 0
    interviewing: int = 0
    offer: int = 0
    rejected: int = 0
    withdrawn: int = 0
    total: int = 0
    follow_ups_due: int = 0


class ApplicationPage(BaseModel):
    items: list[ApplicationListItem]
    total: int
    limit: int
    offset: int
    counts: ApplicationCounts


class ApplicationSort(str, Enum):
    applied_at = "applied_at"
    status_changed_at = "status_changed_at"
    follow_up_on = "follow_up_on"
    company = "company"
