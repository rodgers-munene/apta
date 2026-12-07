import uuid
from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from app.models.job import JobStatus, RemoteScope

_strip = ConfigDict(str_strip_whitespace=True)


class JobCreate(BaseModel):
    model_config = _strip

    title: str = Field(min_length=1, max_length=300)
    company: str = Field(min_length=1, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    source: str = Field(default="manual", min_length=1, max_length=50)
    source_url: HttpUrl | None = None
    description: str = Field(min_length=1)
    fetched_on: date | None = None  # defaults to today in the database


class JobBulkCreate(BaseModel):
    jobs: list[JobCreate] = Field(min_length=1, max_length=200)


class JobUpdate(BaseModel):
    """Partial update. Only fields present in the request are applied."""

    model_config = _strip

    title: str | None = Field(default=None, min_length=1, max_length=300)
    company: str | None = Field(default=None, min_length=1, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, min_length=1)
    status: JobStatus | None = None


class JobListItem(BaseModel):
    """Queue row: everything except the (large) description."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    company: str
    location: str | None
    source: str
    source_url: str | None
    status: JobStatus
    error: str | None
    fetched_on: date
    created_at: datetime
    updated_at: datetime
    # Set by ingestion; null for jobs added by hand.
    posted_at: datetime | None = None
    employment_type: str | None = None
    remote_scope: RemoteScope | None = None
    prefilter_score: int | None = Field(
        default=None, description="Ingestion's 0-100 pre-filter score (no LLM); ingest_meta.score says why."
    )
    prefilter_why: list[str] = Field(
        default_factory=list, description="One reason per part of the pre-filter score (ingest_meta.score.why)."
    )
    rejected_because: list[str] = Field(
        default_factory=list, description="Why ingestion stored the job as rejected (ingest_meta.rejected_because)."
    )
    # From the latest non-superseded draft; null until the job is tailored.
    match_score: int | None = None
    revision_count: int = 0


class JobRead(JobListItem):
    description: str
    external_id: str | None = None
    ingest_meta: dict[str, Any] = Field(
        default_factory=dict, description="Where an ingested job came from (source, search, raw location)."
    )


class JobPage(BaseModel):
    items: list[JobListItem]
    total: int
    limit: int
    offset: int


class JobSourceCount(BaseModel):
    source: str
    count: int


class JobBulkResult(BaseModel):
    created: list[uuid.UUID]
    existing: list[uuid.UUID]


class JobSort(str, Enum):
    fetched_on = "fetched_on"
    created_at = "created_at"
    match_score = "match_score"
    prefilter_score = "prefilter_score"
    company = "company"


class SortOrder(str, Enum):
    asc = "asc"
    desc = "desc"


class TailorRequest(BaseModel):
    instructions: str | None = Field(
        None, max_length=2000, description="Guidance for a regeneration, e.g. 'lead with the AWS work'."
    )
    language: Literal["en", "fr"] = Field(
        "en", description="Language the resume and cover letter are written in."
    )
