"""ATS check: can a text parser read the resume PDF back, in the right order?

Applicant tracking systems parse the PDF's text layer, not what it looks like.
This extracts that text with pypdf and checks that everything in the view model
(the name, contact line, every section heading, role, date, bullet and skill)
is there and in reading order, and that the draft's matched keywords made it
into the text.

Matching ignores case (headings are uppercased by CSS) and, for the order
check, whitespace: text extractors disagree about spaces at line breaks and
between differently-sized lines (pypdf's plain mode joins the name and the
headline; poppler doesn't), while the characters and their order are what a
parser actually depends on.
"""

import io
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader

HEADINGS = {
    "summary": "Summary",
    "experience": "Experience",
    "projects": "Projects",
    "skills": "Skills",
    "education": "Education",
    "certifications": "Certifications",
    "languages": "Languages",
}


def extract_text(source: bytes | Path) -> str:
    data = source.read_bytes() if isinstance(source, Path) else source
    reader = PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text(extraction_mode="layout") for page in reader.pages)


def _normal(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    text = text.replace("•", " ")  # bullet markers
    text = re.sub(r"[‐-―−]", "-", text)  # dashes
    text = re.sub(r"[‘’]", "'", text)
    text = re.sub(r"[“”]", '"', text)
    return re.sub(r"\s+", " ", text).strip()


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", _normal(text))


def expected_items(view: dict) -> list[tuple[str, str]]:
    """(label, text) for everything the resume shows, in reading order."""
    headings = view.get("labels") or HEADINGS
    items: list[tuple[str, str]] = [("name", view["name"])]
    if view.get("headline"):
        items.append(("headline", view["headline"]))
    items += [("contact", c) for c in view["contact"]]
    items += [("link", link["text"]) for link in view["links"]]

    if view.get("summary"):
        items += [("heading", headings["summary"]), ("summary", view["summary"])]

    def entry(kind: str, head: Iterable[str | None], bullets: list[str], label: str) -> None:
        items.extend((f"{kind} {label}", h) for h in head if h)
        items.extend((f"{kind} {label} bullet {i + 1}", b) for i, b in enumerate(bullets))

    if view["experience"]:
        items.append(("heading", headings["experience"]))
        for job in view["experience"]:
            head = (job["title"], job["company"], job.get("location"), job.get("dates"))
            entry("experience", head, job["bullets"], f"'{job['company']}'")

    if view["projects"]:
        items.append(("heading", headings["projects"]))
        for p in view["projects"]:
            head = (p["name"], p.get("role"), p.get("dates"), *p["tech"], p.get("url_text") or p.get("url"))
            entry("project", head, p["bullets"], f"'{p['name']}'")

    if view["skills"]:
        items.append(("heading", headings["skills"]))
        for group in view["skills"]:
            items.append(("skills", f"{group['category']}:"))
            items += [("skills", s) for s in group["items"]]

    if view["education"]:
        items.append(("heading", headings["education"]))
        for e in view["education"]:
            head = (e["degree"], e["institution"], e.get("location"), e.get("dates"))
            entry("education", head, e["details"], f"'{e['institution']}'")

    if view["certifications"]:
        items.append(("heading", headings["certifications"]))
        for c in view["certifications"]:
            items += [("certification", x) for x in (c["name"], c.get("issuer"), c.get("date")) if x]

    if view.get("languages"):
        items.append(("heading", headings["languages"]))
        items += [("language", x) for x in view["languages"]]
    return items


@dataclass
class AtsReport:
    missing: list[str] = field(default_factory=list)
    out_of_order: list[str] = field(default_factory=list)
    missing_keywords: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Everything on the resume is extracted, in order. A missing keyword is
        about the draft's wording, not the PDF, so it is only a warning."""
        return not (self.missing or self.out_of_order)

    def warnings(self) -> list[str]:
        def short(items: list[str]) -> str:
            return "; ".join(items[:5]) + (f" (and {len(items) - 5} more)" if len(items) > 5 else "")

        out = []
        if self.missing:
            out.append(f"ATS check: text not found in the PDF: {short(self.missing)}")
        if self.out_of_order:
            out.append(f"ATS check: text a parser reads out of order: {short(self.out_of_order)}")
        if self.missing_keywords:
            out.append(f"ATS check: matched keywords not in the PDF text: {', '.join(self.missing_keywords)}")
        return out


def check_text(text: str, view: dict, keywords: Iterable[str] = ()) -> AtsReport:
    report = AtsReport()
    squashed = _squash(text)
    cursor = 0
    for label, value in expected_items(view):
        needle = _squash(value)
        if not needle:
            continue
        at = squashed.find(needle, cursor)
        if at >= 0:
            cursor = at + len(needle)
            continue
        snippet = value if len(value) <= 60 else value[:57] + "..."
        if needle in squashed:
            report.out_of_order.append(f"{label}: {snippet!r}")
        else:
            report.missing.append(f"{label}: {snippet!r}")

    normal = _normal(text)
    for kw in keywords:
        words = _normal(kw).split()
        if not words:
            continue
        pattern = r"(?<![a-z0-9])" + r"\s*".join(map(re.escape, words)) + r"(?![a-z0-9])"
        if not re.search(pattern, normal):
            report.missing_keywords.append(kw)
    return report


def check_pdf(source: bytes | Path, view: dict, keywords: Iterable[str] = ()) -> AtsReport:
    return check_text(extract_text(source), view, keywords)
