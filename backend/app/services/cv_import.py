"""A master CV from an uploaded PDF or Word file: text out of the file, Groq sorts it into the
CV's fields, then code adds what the model shouldn't decide (ids, YYYY-MM dates, valid links).

Nothing is saved here. The result goes back to the CV form, where the user checks it; fields
that couldn't be read stay empty and the form flags them (e.g. a job without a start date).
"""

import io
import json
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree

from pydantic import ValidationError
from pypdf import PdfReader

from app.prompts.cv_import import MAX_CV_CHARS, PROMPT_VERSION, ExtractedCV, build_messages
from app.services.groq_client import LLMError, strict_json_schema
from app.services.tailoring import JSONCompleter

MAX_BYTES = 5 * 1024 * 1024
_SCHEMA = strict_json_schema(ExtractedCV)


class CVFileError(ValueError):
    """The file can't be read as a CV (wrong type, damaged, or no text in it)."""


@dataclass
class ImportResult:
    data: dict
    warnings: list[str] = field(default_factory=list)
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0


# --- the file -------------------------------------------------------------------------------

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _pdf_text(content: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            raise CVFileError("The PDF is password-protected. Save a copy without the password and upload that.")
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    except CVFileError:
        raise
    except Exception as e:
        raise CVFileError(f"Couldn't read the PDF ({type(e).__name__}).") from e


def _docx_text(content: bytes) -> str:
    """Paragraphs of word/document.xml, table cells included, in order."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            root = ElementTree.fromstring(z.read("word/document.xml"))
    except Exception as e:
        raise CVFileError(f"Couldn't read the Word file ({type(e).__name__}).") from e
    lines = []
    for p in root.iter(f"{_W}p"):
        parts = []
        for node in p.iter():
            if node.tag == f"{_W}t" and node.text:
                parts.append(node.text)
            elif node.tag in (f"{_W}tab",):
                parts.append("\t")
            elif node.tag in (f"{_W}br", f"{_W}cr"):
                parts.append("\n")
        lines.append("".join(parts))
    return "\n".join(lines)


def extract_text(filename: str, content: bytes) -> str:
    """The CV's text. Raises CVFileError for anything that isn't a readable PDF or .docx."""
    if len(content) > MAX_BYTES:
        raise CVFileError(f"The file is over {MAX_BYTES // (1024 * 1024)} MB.")
    name = filename.lower()
    if content.startswith(b"%PDF") or name.endswith(".pdf"):
        text = _pdf_text(content)
    elif content.startswith(b"PK") or name.endswith(".docx"):
        text = _docx_text(content)
    elif name.endswith(".doc") or content.startswith(b"\xd0\xcf\x11\xe0"):
        raise CVFileError("Old Word files (.doc) can't be read. In Word, save it as .docx or PDF and upload that.")
    else:
        raise CVFileError("Upload the CV as a PDF or a Word (.docx) file.")
    text = unicodedata.normalize("NFKC", text).replace("\x00", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(re.findall(r"\w", text)) < 80:
        raise CVFileError(
            "There's almost no text in this file; it may be a scanned image. Upload the PDF or Word "
            "file the CV was written in."
        )
    return text


# --- tidying the model's answer ------------------------------------------------------------

_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}
_CURRENT = re.compile(r"^(present|current|now|today|ongoing|to date|date)$", re.I)


def year_month(value: str | None) -> tuple[str | None, bool]:
    """("YYYY-MM" or None, whether the month was guessed). Accepts the common ways CVs write dates."""
    if not value:
        return None, False
    v = value.strip().lower().replace(".", " ").replace(",", " ")
    if _CURRENT.match(v):
        return None, False
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})(?:-\d{1,2})?", v):
        y, mo = int(m[1]), int(m[2])
    elif m := re.fullmatch(r"(\d{1,2})\s*/\s*(\d{4})", v):
        mo, y = int(m[1]), int(m[2])
    elif m := re.fullmatch(r"([a-z]{3})[a-z]*\s+(\d{4})", v):
        if m[1] not in _MONTHS:
            return None, False
        mo, y = _MONTHS[m[1]], int(m[2])
    elif m := re.fullmatch(r"(\d{4})", v):
        return f"{m[1]}-01", True
    else:
        return None, False
    if not 1 <= mo <= 12 or not 1950 <= y <= 2100:
        return None, False
    return f"{y:04d}-{mo:02d}", False


def slug(text: str, fallback: str) -> str:
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:40].strip("-")
    return s or fallback


def _url(value: str | None) -> str | None:
    v = (value or "").strip()
    if not v or " " in v or "." not in v:
        return None
    return v if re.match(r"^https?://", v, re.I) else f"https://{v.lstrip('/')}"


def _clean(value: str | None) -> str | None:
    v = (value or "").strip()
    return v or None


def _terms(items: list[str]) -> list[str]:
    return list(dict.fromkeys(t.strip() for t in items if t and t.strip()))


def to_master(x: ExtractedCV) -> tuple[dict, list[str]]:
    """The master CV's shape, with fresh ids. Returns (data, warnings). Values the form must
    still get from the user (a missing email or start date) are left empty and warned about."""
    warnings: list[str] = []
    used: set[str] = set()

    def unique(base: str) -> str:
        out, n = base, 2
        while out in used:
            out, n = f"{base}-{n}", n + 1
        used.add(out)
        return out

    def dates(where: str, start: str | None, end: str | None, need_start: bool) -> tuple[str | None, str | None]:
        s, s_guess = year_month(start)
        e, e_guess = year_month(end)
        if s_guess or e_guess:
            warnings.append(f"{where}: only the year is given, so the month is set to January. Check it.")
        if need_start and not s:
            warnings.append(f"{where}: no start date found. Add it as YYYY-MM.")
        if s and e and e < s:
            e = None
            warnings.append(f"{where}: the end date was before the start, so it was left out.")
        return s, e

    b = x.basics
    email = _clean(b.email) or ""
    if not email:
        warnings.append("No email address found. Add it under Basics.")
    basics = {
        "name": b.name.strip(), "headline": _clean(b.headline), "email": email, "phone": _clean(b.phone),
        "location": _clean(b.location), "summary": _clean(b.summary),
        "links": [{"label": ln.label.strip() or "Link", "url": u} for ln in b.links if (u := _url(ln.url))],
    }

    def highlights(parent: str, texts: list[str]) -> list[dict]:
        return [{"id": unique(f"{parent}-h{i}"), "text": t, "metrics": [], "keywords": []}
                for i, t in enumerate(_terms(texts), start=1)]

    experience = []
    for i, e in enumerate(x.experience, start=1):
        eid = unique(slug(e.company, f"exp-{i}"))
        where = f"{e.title} at {e.company}"
        start, end = dates(where, e.start, e.end, need_start=True)
        experience.append({
            "id": eid, "company": e.company.strip(), "title": e.title.strip(),
            "employment_type": _clean(e.employment_type), "location": _clean(e.location),
            "start": start or "", "end": end, "summary": _clean(e.summary), "tech": _terms(e.tech),
            "highlights": highlights(eid, e.highlights),
        })
    projects = []
    for i, p in enumerate(x.projects, start=1):
        pid = unique(slug(p.name, f"project-{i}"))
        start, end = dates(p.name, p.start, p.end, need_start=False)
        projects.append({
            "id": pid, "name": p.name.strip(), "role": _clean(p.role), "url": _url(p.url),
            "start": start, "end": end, "description": _clean(p.description), "tech": _terms(p.tech),
            "highlights": highlights(pid, p.highlights),
        })
    data = {
        "basics": basics,
        "skills": [{"category": g.category.strip() or "Skills", "keywords": kw}
                   for g in x.skills if (kw := _terms(g.keywords))],
        "experience": experience,
        "projects": projects,
        "education": [{
            "institution": ed.institution.strip(), "degree": ed.degree.strip(), "field": _clean(ed.field),
            "location": _clean(ed.location), "start": _clean(ed.start), "end": _clean(ed.end),
            "details": _terms(ed.details),
        } for ed in x.education],
        "certifications": [{"name": c.name.strip(), "issuer": _clean(c.issuer), "date": _clean(c.date),
                            "url": _url(c.url)} for c in x.certifications],
        "languages": [{"language": lang.language.strip(), "fluency": _clean(lang.fluency)}
                      for lang in x.languages if lang.language.strip()],
    }
    if not experience:
        warnings.append("No jobs found. Add your experience: drafts are tailored from it.")
    return data, warnings


async def import_cv(llm: JSONCompleter, text: str) -> ImportResult:
    """The CV text (from extract_text) in the master CV's shape, for the user to check. Raises LLMError."""
    warnings = []
    if len(text) > MAX_CV_CHARS:
        warnings.append("The CV is very long, so only its first part was read. Check the older entries.")
    res = await llm.complete_json(build_messages(text), schema_name="master_cv_import", schema=_SCHEMA)
    try:
        extracted = ExtractedCV.model_validate(json.loads(res.content))
    except (json.JSONDecodeError, ValidationError) as e:
        raise LLMError(f"Groq's answer wasn't a CV ({type(e).__name__}). Try again.") from e
    data, more = to_master(extracted)
    return ImportResult(data, warnings + more, f"{res.model} ({PROMPT_VERSION})",
                        res.prompt_tokens, res.completion_tokens)
