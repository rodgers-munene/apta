"""Shape of master_cvs.data.

Every highlight carries a stable `id`, so tailored bullets can cite which source
facts they were built from (TailoredBullet.source_ids). The review screen uses
that to show the original next to the rewrite and to catch invented claims.
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

Slug = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=80)]
YearMonth = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="YYYY-MM")]


class Link(BaseModel):
    label: str
    url: HttpUrl


class Metric(BaseModel):
    """A quantified result, e.g. {label: "p99 latency", value: 40, unit: "%", direction: "decrease"}."""

    label: str
    value: float
    unit: str | None = None
    direction: str | None = Field(default=None, pattern="^(increase|decrease)$")


class Highlight(BaseModel):
    id: Slug
    text: str
    metrics: list[Metric] = []
    keywords: list[str] = []


class Basics(BaseModel):
    name: str
    pronouns: str | None = None
    headline: str | None = None
    email: str
    phone: str | None = None
    location: str | None = None
    summary: str | None = None
    links: list[Link] = []


class SkillGroup(BaseModel):
    category: str  # "Languages", "Infrastructure", ...
    keywords: list[str]


class Experience(BaseModel):
    id: Slug
    company: str
    title: str
    employment_type: str | None = None  # "Full-time", "Contract", "Board", ...
    location: str | None = None
    start: YearMonth
    end: YearMonth | None = None  # None = current role
    summary: str | None = None
    tech: list[str] = []
    highlights: list[Highlight] = []


class Project(BaseModel):
    id: Slug
    name: str
    role: str | None = None
    url: HttpUrl | None = None
    start: YearMonth | None = None
    end: YearMonth | None = None
    description: str | None = None
    tech: list[str] = []
    highlights: list[Highlight] = []


class Education(BaseModel):
    institution: str
    degree: str
    field: str | None = None
    location: str | None = None
    start: str | None = None
    end: str | None = None
    details: list[str] = []


class Certification(BaseModel):
    name: str
    issuer: str | None = None
    date: str | None = None
    url: HttpUrl | None = None


class SpokenLanguage(BaseModel):
    """A human language the candidate speaks (programming languages go in skills)."""

    language: str  # "French"
    fluency: str | None = None  # "Fluent", "Native", "B2", ...


class MasterCVData(BaseModel):
    basics: Basics
    skills: list[SkillGroup] = []
    experience: list[Experience] = []
    projects: list[Project] = []
    education: list[Education] = []
    certifications: list[Certification] = []
    languages: list[SpokenLanguage] = []

    @model_validator(mode="after")
    def _check_ids_and_dates(self) -> "MasterCVData":
        # Tailored bullets cite ids, so ids must be unique across the whole CV.
        errors: list[str] = []
        seen: dict[str, str] = {}

        def claim(id_: str, where: str) -> None:
            if id_ in seen:
                errors.append(f"duplicate id '{id_}' ({seen[id_]} and {where})")
            else:
                seen[id_] = where

        for kind, items in (("experience", self.experience), ("project", self.projects)):
            for item in items:
                claim(item.id, f"{kind} {item.id}")
                for h in item.highlights:
                    claim(h.id, f"highlight in {kind} {item.id}")
                if item.start and item.end and item.end < item.start:
                    errors.append(f"{kind} {item.id}: end {item.end} is before start {item.start}")
        if errors:
            raise ValueError("; ".join(errors))
        return self

    def highlight_ids(self) -> set[str]:
        return {h.id for item in [*self.experience, *self.projects] for h in item.highlights}


# --- API payloads -----------------------------------------------------------


class MasterCVCreate(BaseModel):
    label: str = Field(default="Default", max_length=120)
    activate: bool = True
    data: MasterCVData


class MasterCVSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    label: str
    version: int
    is_active: bool
    created_at: datetime


class MasterCVVersion(MasterCVSummary):
    drafts: int = Field(description="How many tailored drafts were made from this version.")


class MasterCVRead(MasterCVSummary):
    updated_at: datetime
    data: MasterCVData


class CVImport(BaseModel):
    """A CV read from an uploaded file, not saved: the master CV's fields for the form to check."""

    data: dict = Field(
        description="MasterCVData's shape. Values that couldn't be read are empty (\"\" or null) for the form to flag."
    )
    warnings: list[str] = Field(description="What to check before saving, e.g. a guessed month or a missing email.")
    model: str = Field(description="The model (and prompt version) that read it.")
    tokens: int
