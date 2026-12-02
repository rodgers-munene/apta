"""Lay resume HTML out with WeasyPrint and write PDFs.

    layout(html)                -> WeasyPrint document (pages)
    fit_layout(view, page_size) -> the density to use, its HTML and its layout
    write_resume_pdf(...)       -> PDF on disk + page-count warnings

The PDF is made from exactly the HTML the preview route serves. That HTML loads
the bundled fonts from /assets/...; the browser fetches those from the API, and
WeasyPrint reads the same files from app/static through `fetch_asset`. Every other
fetch is refused, so the PDF never depends on the network or on files outside
app/static, and it looks the same on any machine.

WeasyPrint needs Pango, which is installed in the api image; it is imported
inside the functions that use it, so the rest of the app runs without it.
"""

import logging
import mimetypes
import os
import re
import tempfile
import unicodedata
import uuid
from dataclasses import dataclass, field
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.config import get_settings
from app.services.ats import AtsReport, check_pdf
from app.services.render import DENSITIES, Density, PageSize, render_resume_html

if TYPE_CHECKING:
    from weasyprint import Document

log = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
STATIC_DIR = BACKEND_DIR / "app" / "static"

# Base URL the HTML is laid out against. ".invalid" can never resolve (RFC 2606),
# so even if fetch_asset let something through, nothing would leave the machine.
ASSET_ORIGIN = "https://apta.invalid/"
_ASSET_PREFIX = ASSET_ORIGIN + "assets/"

# Slim images have no /etc/mime.types; this also gives the /assets route the right types.
for _ext, _type in ((".ttf", "font/ttf"), (".otf", "font/otf"), (".woff", "font/woff"), (".woff2", "font/woff2")):
    mimetypes.add_type(_type, _ext)


# --- assets ----------------------------------------------------------------------

@lru_cache(maxsize=16)
def _read_static(rel: str) -> bytes:
    path = (STATIC_DIR / rel).resolve()
    if not path.is_relative_to(STATIC_DIR) or not path.is_file():
        raise FileNotFoundError(rel)
    return path.read_bytes()


def fetch_asset(url: str, *args, **kwargs) -> dict:
    """WeasyPrint url_fetcher: serve /assets/* from app/static, refuse the rest."""
    if not url.startswith(_ASSET_PREFIX):
        raise ValueError(f"resume PDFs only load bundled assets, refused: {url}")
    rel = url.removeprefix(_ASSET_PREFIX).split("?", 1)[0].split("#", 1)[0]
    data = _read_static(rel)
    mime = mimetypes.guess_type(rel)[0] or "application/octet-stream"
    return {"string": data, "mime_type": mime, "redirected_url": url}


# --- layout ----------------------------------------------------------------------

def layout(html: str) -> "Document":
    from weasyprint import HTML

    return HTML(string=html, base_url=ASSET_ORIGIN, url_fetcher=fetch_asset).render()


def count_pages(html: str) -> int:
    return len(layout(html).pages)


@dataclass
class Fitted:
    html: str
    density: Density
    document: "Document"

    @property
    def pages(self) -> int:
        return len(self.document.pages)


def fit_layout(view: dict, page_size: PageSize = "A4") -> Fitted:
    """Normal density if it fits on one page. Otherwise compact, but only if that
    saves a page; a resume that is two pages either way stays easier to read."""
    best: Fitted | None = None
    for density in DENSITIES:
        html = render_resume_html(view, page_size, density)
        fitted = Fitted(html, density, layout(html))
        if fitted.pages <= 1:
            return fitted
        if best is None or fitted.pages < best.pages:
            best = fitted
    assert best is not None
    return best


def fit_to_page(view: dict, page_size: PageSize = "A4") -> tuple[str, Density, int]:
    """fit_layout, as (html, density, page count) for the preview route."""
    f = fit_layout(view, page_size)
    return f.html, f.density, f.pages


# --- files -----------------------------------------------------------------------

def storage_dir() -> Path:
    d = Path(get_settings().pdf_storage_dir)
    return d if d.is_absolute() else BACKEND_DIR / d


def user_dir(user_id: uuid.UUID) -> Path:
    """storage/pdfs/{user_id}: everything one user's jobs produced (removed with the user).

    PDFs made before Day 30 sit at storage/pdfs/{job_id}/...; their stored relative paths
    keep working, and they belong to the admin, who owned all data then."""
    return storage_dir() / str(user_id)


def storage_path(user_id: uuid.UUID, job_id: uuid.UUID, revision: int) -> Path:
    """storage/pdfs/{user_id}/{job_id}/r{revision}.pdf"""
    return user_dir(user_id) / str(job_id) / f"r{revision}.pdf"


_NON_WORD = re.compile(r"[^A-Za-z0-9]+")


def _filename_part(text: str | None, max_len: int = 40) -> str:
    """"Acme, Inc." -> "Acme-Inc"; accents are folded to ASCII ("José" -> "Jose")."""
    ascii_text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    words = [w for w in _NON_WORD.split(ascii_text.replace("&", " and ")) if w]
    out = ""
    for w in words:  # cut on a word boundary
        candidate = f"{out}-{w}" if out else w
        if len(candidate) > max_len:
            break
        out = candidate
    return out or (words[0][:max_len] if words else "")


def download_filename(name: str, company: str | None, role: str | None) -> str:
    """Name_Company_Role.pdf, e.g. "Jane-Doe_Acme-Inc_Senior-Backend-Engineer.pdf"."""
    parts = [p for p in (_filename_part(name), _filename_part(company), _filename_part(role)) if p]
    return "_".join(parts or ["Resume"]) + ".pdf"


@dataclass
class PdfResult:
    path: Path
    filename: str  # suggested download name
    pages: int
    density: Density
    page_size: PageSize
    warnings: list[str] = field(default_factory=list)  # page count and ATS check
    ats: AtsReport = field(default_factory=AtsReport)
    html: str = field(default="", repr=False)  # the exact HTML the PDF was made from


def page_warnings(pages: int, max_pages: int) -> list[str]:
    if pages > max_pages:
        return [f"Resume runs to {pages} pages; the target is at most {max_pages}. Trim bullets or sections."]
    return []


def write_resume_pdf(
    view: dict,
    path: Path,
    *,
    filename: str,
    page_size: PageSize = "A4",
    max_pages: int | None = None,
    keywords: Iterable[str] = (),
) -> PdfResult:
    """Fit the view to the page and write the PDF to `path` (atomically).

    Checks the page count against `max_pages` (default: RESUME_MAX_PAGES) and
    runs the ATS text-extraction check (services/ats.py), including that each of
    `keywords` is in the text. Problems become `warnings`; the PDF is written anyway.
    """
    fitted = fit_layout(view, page_size)
    data = fitted.document.write_pdf()
    limit = get_settings().resume_max_pages if max_pages is None else max_pages
    report = check_pdf(data, view, keywords)
    warnings = page_warnings(fitted.pages, limit) + report.warnings()
    for w in warnings:
        log.warning("%s: %s", path, w)

    path.parent.mkdir(parents=True, exist_ok=True)
    # Write next to the target, then rename: a reader never sees half a PDF.
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".pdf.tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise

    return PdfResult(
        path=path,
        filename=filename,
        pages=fitted.pages,
        density=fitted.density,
        page_size=page_size,
        warnings=warnings,
        ats=report,
        html=fitted.html,
    )
