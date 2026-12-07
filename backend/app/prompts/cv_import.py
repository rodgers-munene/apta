"""Prompt for turning the text of an uploaded CV (PDF or Word) into the master CV's fields.

The model only copies and sorts what the CV says; ids, date formats and links are fixed in
code (app.services.cv_import), and the user checks everything in the CV form before saving.
Bump PROMPT_VERSION whenever the wording changes.
"""

from pydantic import BaseModel, Field

PROMPT_VERSION = "cv_import_v2"
MAX_CV_CHARS = 30_000  # ~7,500 tokens; longer CVs are cut, with a warning


class XLink(BaseModel):
    label: str
    url: str


class XBasics(BaseModel):
    name: str
    headline: str | None
    email: str | None
    phone: str | None
    location: str | None
    summary: str | None
    links: list[XLink]


class XSkillGroup(BaseModel):
    category: str
    keywords: list[str]


class XExperience(BaseModel):
    company: str
    title: str
    employment_type: str | None
    location: str | None
    start: str | None = Field(description="YYYY-MM")
    end: str | None = Field(description="YYYY-MM; null if this is the current role")
    summary: str | None
    tech: list[str]
    highlights: list[str]


class XProject(BaseModel):
    name: str
    role: str | None
    url: str | None
    start: str | None
    end: str | None
    description: str | None
    tech: list[str]
    highlights: list[str]


class XEducation(BaseModel):
    institution: str
    degree: str
    field: str | None
    location: str | None
    start: str | None
    end: str | None
    details: list[str]


class XCertification(BaseModel):
    name: str
    issuer: str | None
    date: str | None
    url: str | None


class XLanguage(BaseModel):
    language: str
    fluency: str | None


class ExtractedCV(BaseModel):
    """What the model returns: the CV's content, without ids."""

    basics: XBasics
    skills: list[XSkillGroup]
    experience: list[XExperience]
    projects: list[XProject]
    education: list[XEducation]
    certifications: list[XCertification]
    languages: list[XLanguage]


SYSTEM_PROMPT = """\
You copy the content of a CV into a JSON object that matches the provided schema. \
The CV's text was extracted from a PDF or Word file, so line breaks, columns and \
bullet characters may be out of place.

Rules:
- Copy, don't write. Use only what the CV says. Never invent or improve employers, \
titles, dates, numbers, skills or results. Keep the CV's own wording for highlights; \
you may only drop bullet characters and join lines that were broken mid-sentence.
- Unknown or missing values are null (or an empty list), never a guess.
- experience: every job, newest first. One highlight per bullet or achievement. \
Dates as YYYY-MM ("Mar 2021" -> "2021-03"; a year alone -> "YYYY-01"). The current \
role has end null.
- projects: side, open-source or portfolio projects listed separately from jobs.
- skills: grouped as the CV groups them; otherwise sensible groups such as \
"Languages", "Frameworks", "Tools". tech: the tools a job or project names.
- basics.headline: the CV's own one-line title, if it has one. basics.summary: the \
profile or summary paragraph, if it has one.
- links: LinkedIn, GitHub, portfolio and similar, as full URLs.
- languages: spoken languages only (e.g. English, French, Swahili) with the level the \
CV gives (e.g. "Fluent", "Native", "B2"), or null. Programming languages go in skills.
"""


def build_messages(text: str) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"<cv>\n{text[:MAX_CV_CHARS]}\n</cv>"},
    ]
