import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.draft import DraftStatus
from app.schemas.tailoring import TailoredContent


class PdfInfo(BaseModel):
    """The PDF rendered when the draft was approved."""

    url: str = Field(description="GET this to download it; add ?inline=true to show it in the browser.")
    filename: str
    pages: int
    density: str
    page_size: str
    warnings: list[str]
    rendered_at: datetime


class DraftChecks(BaseModel):
    """The tailoring checks, re-run on the current `content` (so they cover your edits).

    Advisory: they never block an edit or an approval."""

    facts: list[str] = Field(description="Claims the CV doesn't back up, e.g. a number not in the cited highlight.")
    style: list[str] = Field(description="Filler words, long bullets, cover-letter length.")


class DraftSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_id: uuid.UUID
    revision: int
    status: DraftStatus
    model: str
    prompt_version: str
    match_score: int | None
    created_at: datetime
    updated_at: datetime
    approved_at: datetime | None
    edited: bool = Field(False, description="`content` differs from the model's original output.")


class DraftRead(DraftSummary):
    master_cv_id: uuid.UUID
    matched_keywords: list[str]
    missing_keywords: list[str]
    content: TailoredContent = Field(description="What the resume is rendered from; holds your edits.")
    ai_output: TailoredContent = Field(description="The model's original output, never changed.")
    generation_meta: dict[str, Any] = Field(description="Model, prompt, attempts, token usage, and `pdf` once approved.")
    checks: DraftChecks
    pdf: PdfInfo | None = None
    job_changed: bool = Field(
        False,
        description="The job's title, company, location or description was edited after this draft was "
        "tailored; regenerate to tailor to the new version.",
    )
