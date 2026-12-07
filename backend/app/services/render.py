"""Render resumes from the master CV and a draft.

    build_view(cv, content)  -> flat view model (see templates/resume.html.j2)
    render_resume_html(view) -> HTML

Laying the HTML out into pages and PDFs is in services/pdf.py.

The draft's `content` decides *what* is said (summary, bullets, emphasis); the
CV supplies the facts around it (titles, companies, dates, contact details), so
a reviewer edit can never change an employer or a date.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from app.schemas.master_cv import MasterCVData
from app.schemas.tailoring import TailoredBullet, TailoredContent, TailoredSection

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"

PageSize = Literal["A4", "Letter"]
Language = Literal["en", "fr"]
LANGUAGES: tuple[Language, ...] = ("en", "fr")
Density = Literal["normal", "compact"]
DENSITIES: tuple[Density, ...] = ("normal", "compact")

_YEAR_MONTH = re.compile(r"^(\d{4})-(\d{2})$")

# Fixed text on the resume, per draft language. CV facts (titles, companies,
# skill group names) are shown as the master CV writes them.
LABELS: dict[Language, dict[str, str]] = {
    "en": {
        "summary": "Summary", "experience": "Experience", "projects": "Projects", "skills": "Skills",
        "education": "Education", "certifications": "Certifications", "languages": "Languages",
        "key_skills": "Key Skills", "present": "Present", "resume": "Resume",
    },
    "fr": {
        "summary": "Profil", "experience": "Expérience professionnelle", "projects": "Projets",
        "skills": "Compétences", "education": "Formation", "certifications": "Certifications",
        "languages": "Langues", "key_skills": "Compétences clés", "present": "aujourd'hui", "resume": "CV",
    },
}
_MONTHS: dict[Language, tuple[str, ...]] = {
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "fr": ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."),
}


class RenderError(Exception):
    """The draft can't be rendered against its CV (e.g. an unknown ref_id)."""


@dataclass
class RenderOptions:
    # Skill groups to leave off the resume, matched case-insensitively (e.g. {"Soft Skills"}).
    omit_skill_groups: set[str] = field(default_factory=set)
    language: Language = "en"


# --- formatting ------------------------------------------------------------------

def format_month(value: str | None, language: Language = "en") -> str | None:
    """"2026-03" -> "Mar 2026" ("mars 2026" in French); anything else is passed through as written."""
    if not value:
        return None
    if m := _YEAR_MONTH.match(value.strip()):
        month = date(int(m[1]), int(m[2]), 1)
        return f"{_MONTHS[language][month.month - 1]} {month.year}"
    return value.strip()


def format_range(
    start: str | None, end: str | None, *, open_ended: bool, language: Language = "en"
) -> str | None:
    """open_ended: a missing end means "Present" (jobs), not "unknown" (education)."""
    a = format_month(start, language)
    b = format_month(end, language) or (LABELS[language]["present"] if open_ended and a else None)
    if a and b:
        return a if a == b else f"{a} - {b}"
    return a or b


def link_text(url: str) -> str:
    """https://www.linkedin.com/in/x/ -> linkedin.com/in/x"""
    text = re.sub(r"^[a-z]+://", "", str(url), flags=re.I)
    return text.removeprefix("www.").rstrip("/")


# --- view model ------------------------------------------------------------------

def _bullets(section: TailoredSection) -> list[str]:
    return [b.text.strip() for b in section.bullets if b.text.strip()]


def _ordered(kind: str, sections: list[TailoredSection], cv_ids: list[str]) -> list[TailoredSection]:
    """Draft sections in CV order. Unknown ids are an error, not something to skip."""
    by_id: dict[str, TailoredSection] = {}
    for s in sections:
        if s.ref_id not in cv_ids:
            raise RenderError(f"{kind} ref_id '{s.ref_id}' is not in the CV this draft was made from")
        if s.ref_id in by_id:
            raise RenderError(f"{kind} ref_id '{s.ref_id}' appears more than once")
        by_id[s.ref_id] = s
    return [by_id[i] for i in cv_ids if i in by_id]


def _skills(cv: MasterCVData, emphasize: list[str], opts: RenderOptions) -> list[dict]:
    omit = {g.lower() for g in opts.omit_skill_groups}
    key: list[str] = []
    for s in emphasize:
        s = s.strip()
        if s and s.lower() not in {k.lower() for k in key}:
            key.append(s)
    taken = {k.lower() for k in key}

    groups = [{"category": LABELS[opts.language]["key_skills"], "items": key}] if key else []
    for g in cv.skills:
        if g.category.lower() in omit:
            continue
        items = [k for k in g.keywords if k.lower() not in taken]
        if items:
            groups.append({"category": g.category, "items": items})
    return groups


def build_view(
    cv: MasterCVData, content: TailoredContent, options: RenderOptions | None = None
) -> dict:
    opts = options or RenderOptions()
    lang = opts.language
    b = cv.basics
    experience = {e.id: e for e in cv.experience}
    projects = {p.id: p for p in cv.projects}

    view_experience = []
    for s in _ordered("experience", content.experience, list(experience)):
        e = experience[s.ref_id]
        view_experience.append({
            "title": e.title,
            "company": e.company,
            "location": e.location,
            "dates": format_range(e.start, e.end, open_ended=True, language=lang),
            "bullets": _bullets(s),
        })

    view_projects = []
    for s in _ordered("projects", content.projects, list(projects)):
        p = projects[s.ref_id]
        view_projects.append({
            "name": p.name,
            "role": p.role,
            "dates": format_range(p.start, p.end, open_ended=False, language=lang),
            "tech": list(p.tech),
            "url": str(p.url) if p.url else None,
            "url_text": link_text(p.url) if p.url else None,
            "bullets": _bullets(s),
        })

    return {
        "lang": lang,
        "labels": LABELS[lang],
        "name": b.name,
        "headline": b.headline,
        "contact": [x for x in (b.email, b.phone, b.location) if x],
        "links": [{"label": l.label, "url": str(l.url), "text": link_text(l.url)} for l in b.links],
        "summary": content.summary.strip() or None,
        "experience": view_experience,
        "projects": view_projects,
        "skills": _skills(cv, content.skills_to_emphasize, opts),
        "education": [
            {
                "degree": (f"{e.degree} in {e.field}" if lang == "en" else f"{e.degree} - {e.field}")
                if e.field else e.degree,
                "institution": e.institution,
                "location": e.location,
                "dates": format_range(e.start, e.end, open_ended=False, language=lang),
                "details": list(e.details),
            }
            for e in cv.education
        ],
        "certifications": [
            {"name": c.name, "issuer": c.issuer, "date": format_month(c.date, lang)} for c in cv.certifications
        ],
        "languages": [f"{x.language} ({x.fluency})" if x.fluency else x.language for x in cv.languages],
    }


def master_content(cv: MasterCVData) -> TailoredContent:
    """The whole CV as draft content: every role, project and highlight, untailored.

    Used to preview the master CV with the same template the drafts use.
    """

    def section(item) -> TailoredSection:
        return TailoredSection(
            ref_id=item.id, bullets=[TailoredBullet(text=h.text, source_ids=[h.id]) for h in item.highlights]
        )

    return TailoredContent(
        summary=cv.basics.summary or "",
        experience=[section(e) for e in cv.experience],
        projects=[section(p) for p in cv.projects],
        matched_keywords=[],
        missing_keywords=[],
        match_score=0,
        cover_letter="",
    )


# --- HTML ------------------------------------------------------------------------

@lru_cache
def get_env() -> Environment:
    # StrictUndefined: a missing field fails loudly instead of rendering blank.
    return Environment(
        loader=FileSystemLoader(TEMPLATES_DIR),
        autoescape=select_autoescape(["html", "j2"]),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def render_resume_html(view: dict, page_size: PageSize = "A4", density: Density = "normal") -> str:
    # Views built before languages existed (or by hand in tests) are English with no Languages section.
    view = {"lang": "en", "labels": LABELS["en"], "languages": [], **view}
    return get_env().get_template("resume.html.j2").render(resume=view, page_size=page_size, density=density)
