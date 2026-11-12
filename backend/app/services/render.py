"""Render resumes from the master CV and a draft.

    build_view(cv, content)  -> flat view model (see templates/resume.html.j2)
    render_resume_html(view) -> HTML
    fit_to_page(view)        -> HTML at the densest-needed density, page count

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
from app.schemas.tailoring import TailoredContent, TailoredSection

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"

PageSize = Literal["A4", "Letter"]
Density = Literal["normal", "compact"]
DENSITIES: tuple[Density, ...] = ("normal", "compact")

_YEAR_MONTH = re.compile(r"^(\d{4})-(\d{2})$")


class RenderError(Exception):
    """The draft can't be rendered against its CV (e.g. an unknown ref_id)."""


@dataclass
class RenderOptions:
    # Skill groups to leave off the resume, matched case-insensitively (e.g. {"Soft Skills"}).
    omit_skill_groups: set[str] = field(default_factory=set)
    key_skills_label: str = "Key Skills"


# --- formatting ------------------------------------------------------------------

def format_month(value: str | None) -> str | None:
    """"2026-03" -> "Mar 2026"; anything else is passed through as written."""
    if not value:
        return None
    if m := _YEAR_MONTH.match(value.strip()):
        return date(int(m[1]), int(m[2]), 1).strftime("%b %Y")
    return value.strip()


def format_range(start: str | None, end: str | None, *, open_ended: bool) -> str | None:
    """open_ended: a missing end means "Present" (jobs), not "unknown" (education)."""
    a = format_month(start)
    b = format_month(end) or ("Present" if open_ended and a else None)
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

    groups = [{"category": opts.key_skills_label, "items": key}] if key else []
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
            "dates": format_range(e.start, e.end, open_ended=True),
            "bullets": _bullets(s),
        })

    view_projects = []
    for s in _ordered("projects", content.projects, list(projects)):
        p = projects[s.ref_id]
        view_projects.append({
            "name": p.name,
            "role": p.role,
            "dates": format_range(p.start, p.end, open_ended=False),
            "tech": list(p.tech),
            "url": str(p.url) if p.url else None,
            "url_text": link_text(p.url) if p.url else None,
            "bullets": _bullets(s),
        })

    return {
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
                "degree": f"{e.degree} in {e.field}" if e.field else e.degree,
                "institution": e.institution,
                "location": e.location,
                "dates": format_range(e.start, e.end, open_ended=False),
                "details": list(e.details),
            }
            for e in cv.education
        ],
        "certifications": [
            {"name": c.name, "issuer": c.issuer, "date": format_month(c.date)} for c in cv.certifications
        ],
    }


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
    return get_env().get_template("resume.html.j2").render(resume=view, page_size=page_size, density=density)


def count_pages(html: str) -> int:
    from weasyprint import HTML  # needs Pango; present in the api image

    return len(HTML(string=html, base_url=str(TEMPLATES_DIR)).render().pages)


def fit_to_page(view: dict, page_size: PageSize = "A4") -> tuple[str, Density, int]:
    """Use the normal density unless it overflows one page, then try compact.

    Returns (html, density used, page count). If even compact overflows, the
    compact version is returned and the caller can warn about the page count.
    """
    html, pages = "", 0
    for density in DENSITIES:
        html = render_resume_html(view, page_size, density)
        pages = count_pages(html)
        if pages <= 1:
            return html, density, pages
    return html, DENSITIES[-1], pages
