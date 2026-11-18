import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class IngestSourceInfo(BaseModel):
    name: str
    description: str
    scheduled: bool = Field(description="Run by the worker on the schedule (INGEST_SOURCES).")


class IngestRunRequest(BaseModel):
    sources: list[str] | None = Field(
        None, description="Source names to run now. Omit to run the scheduled ones (INGEST_SOURCES)."
    )


class IngestStarted(BaseModel):
    sources: list[str]
    run_ids: list[uuid.UUID]


class IngestRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source: str
    trigger: str
    started_at: datetime
    finished_at: datetime | None
    fetched: int
    new: int = Field(description="Stored as queued.")
    rejected: int = Field(description="Stored as rejected: below the score threshold or a search.json filter.")
    duplicate: int
    filtered: int
    errors: int
    error: str | None
    ok: bool
