"""PDF output: file names and paths, bundled fonts, page fitting, and drafts to disk."""

import copy
import json
import uuid
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.services import drafts, pdf
from app.services.render import render_resume_html
from tests.conftest import BACKEND_DIR
from tests.test_render import _draft_id
from tests.test_tailor import FakeLLM, cv, good_output, make_job, use_llm  # noqa: F401  (fixtures)

SAMPLE = json.loads((BACKEND_DIR / "data" / "sample_resume.json").read_text())
FONTS = ("fonts/LiberationSans-Regular.ttf", "fonts/LiberationSans-Bold.ttf")


def needs_weasyprint() -> None:
    try:
        import weasyprint  # noqa: F401
    except OSError:
        pytest.skip("WeasyPrint system libraries not installed; run in the api container")


@pytest.fixture
def view() -> dict:
    return copy.deepcopy(SAMPLE)


def long_view(view: dict, factor: int) -> dict:
    view["experience"] = view["experience"] * factor
    view["projects"] = view["projects"] * factor
    return view


@pytest.fixture
def storage(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("PDF_STORAGE_DIR", str(tmp_path / "pdfs"))
    get_settings.cache_clear()
    yield tmp_path / "pdfs"
    get_settings.cache_clear()


# --- names and paths (no WeasyPrint needed) --------------------------------------

@pytest.mark.parametrize(
    ("name", "company", "role", "expected"),
    [
        ("Jane Doe", "Acme", "Backend Engineer", "Jane-Doe_Acme_Backend-Engineer.pdf"),
        ("José Núñez", "Acme, Inc.", "Sr. Engineer (Remote)", "Jose-Nunez_Acme-Inc_Sr-Engineer-Remote.pdf"),
        ("Jane Doe", "Smith & Co / EU", "Data/ML Engineer", "Jane-Doe_Smith-and-Co-EU_Data-ML-Engineer.pdf"),
        ("Jane Doe", None, "", "Jane-Doe.pdf"),
        ("李雷", "", None, "Resume.pdf"),
        ("Jane Doe", "Acme", "../../etc/passwd", "Jane-Doe_Acme_etc-passwd.pdf"),
    ],
)
def test_download_filename(name, company, role, expected):
    assert pdf.download_filename(name, company, role) == expected


def test_download_filename_cuts_long_parts_on_words():
    role = "Senior Staff Backend Platform Engineer, Payments Infrastructure and Reliability"
    out = pdf.download_filename("Jane Doe", "Acme", role)
    assert out == "Jane-Doe_Acme_Senior-Staff-Backend-Platform-Engineer.pdf"


def test_storage_path(storage):
    user_id, job_id = uuid.uuid4(), uuid.uuid4()
    assert pdf.storage_path(user_id, job_id, 3) == storage / str(user_id) / str(job_id) / "r3.pdf"


def test_relative_storage_dir_is_under_backend(monkeypatch):
    monkeypatch.setenv("PDF_STORAGE_DIR", "storage/pdfs")
    get_settings.cache_clear()
    try:
        user_id, job_id = uuid.uuid4(), uuid.uuid4()
        assert pdf.storage_path(user_id, job_id, 1) == BACKEND_DIR / "storage" / "pdfs" / str(user_id) / str(job_id) / "r1.pdf"
    finally:
        get_settings.cache_clear()


def test_page_warnings():
    assert pdf.page_warnings(2, 2) == []
    [w] = pdf.page_warnings(3, 2)
    assert "3 pages" in w and "at most 2" in w


# --- asset fetcher ---------------------------------------------------------------

def test_fetch_asset_serves_bundled_fonts():
    for rel in FONTS:
        got = pdf.fetch_asset(pdf.ASSET_ORIGIN + "assets/" + rel)
        assert got["string"] == (pdf.STATIC_DIR / rel).read_bytes()
        assert got["mime_type"].startswith("font/")


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/font.ttf",
        "file:///etc/passwd",
        pdf.ASSET_ORIGIN + "app/core/config.py",
        pdf.ASSET_ORIGIN + "assets/../core/config.py",
        pdf.ASSET_ORIGIN + "assets/fonts/missing.ttf",
    ],
)
def test_fetch_asset_refuses_everything_else(url):
    with pytest.raises((ValueError, FileNotFoundError)):
        pdf.fetch_asset(url)


async def test_assets_route_serves_fonts(client):
    r = await client.get("/assets/" + FONTS[0])
    assert r.status_code == 200 and r.content == (pdf.STATIC_DIR / FONTS[0]).read_bytes()
    assert r.headers["content-type"] == "font/ttf"


# --- layout and writing ----------------------------------------------------------

def test_layout_loads_the_bundled_fonts(view, monkeypatch):
    needs_weasyprint()
    fetched: list[str] = []
    real = pdf.fetch_asset

    def spy(url, *a, **kw):
        fetched.append(url)
        return real(url, *a, **kw)

    monkeypatch.setattr(pdf, "fetch_asset", spy)
    pdf.layout(render_resume_html(view))
    assert sorted(fetched) == sorted(pdf.ASSET_ORIGIN + "assets/" + f for f in FONTS)


def test_pdf_embeds_only_liberation_sans(view):
    needs_weasyprint()
    doc = pdf.layout(render_resume_html(view))
    doc.write_pdf()  # Document.fonts is filled in while writing
    assert {f.family for f in doc.fonts.values()} == {b"Liberation Sans"}
    assert len(doc.fonts) == 2  # regular and bold, no fallback font


def test_fit_layout_prefers_normal(view):
    needs_weasyprint()
    f = pdf.fit_layout(view)
    assert (f.density, f.pages) == ("normal", 1)


def test_fit_layout_uses_compact_only_when_it_saves_a_page(view):
    needs_weasyprint()
    for factor in (2, 3, 6):
        v = long_view(copy.deepcopy(view), factor)
        normal = pdf.count_pages(render_resume_html(v, density="normal"))
        compact = pdf.count_pages(render_resume_html(v, density="compact"))
        f = pdf.fit_layout(v)
        expected = "normal" if normal <= 1 or compact >= normal else "compact"
        assert f.density == expected and f.pages == min(normal, compact), (factor, normal, compact)


def test_write_resume_pdf(view, tmp_path):
    needs_weasyprint()
    path = tmp_path / "job" / "r1.pdf"
    result = pdf.write_resume_pdf(view, path, filename="x.pdf", page_size="Letter")
    data = path.read_bytes()
    assert data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF")
    assert (result.pages, result.density, result.page_size, result.warnings) == (1, "normal", "Letter", [])
    assert "size: Letter;" in result.html
    assert list(path.parent.iterdir()) == [path]  # no temp files left behind


def test_write_resume_pdf_warns_when_too_long(view, tmp_path):
    needs_weasyprint()
    result = pdf.write_resume_pdf(long_view(view, 6), tmp_path / "r1.pdf", filename="x.pdf", max_pages=1)
    assert result.pages > 1 and result.path.exists()
    assert len(result.warnings) == 1 and f"{result.pages} pages" in result.warnings[0]


def test_write_resume_pdf_overwrites(view, tmp_path):
    needs_weasyprint()
    path = tmp_path / "r1.pdf"
    path.write_bytes(b"old")
    pdf.write_resume_pdf(view, path, filename="x.pdf")
    assert path.read_bytes().startswith(b"%PDF-")


# --- drafts ----------------------------------------------------------------------

async def test_render_draft_pdf(client, session, cv, use_llm, storage):
    needs_weasyprint()
    draft_id = await _draft_id(client, session, use_llm)
    from app.models import TailoredDraft

    d = await session.get(TailoredDraft, uuid.UUID(draft_id))
    result = await drafts.render_draft_pdf(session, d)

    assert result.path == storage / str(d.user_id) / str(d.job_id) / "r1.pdf" and result.path.exists()
    assert result.filename == "Alex-Rivera_Acme_Backend-Engineer.pdf"
    assert result.pages == 1 and result.ats.ok
    assert d.pdf_path is None  # recording it is approval's job (Day 9)

    # The PDF is made from exactly the HTML the preview serves.
    preview = await client.get(f"/drafts/{draft_id}/preview")
    assert preview.text == result.html
    assert preview.headers["x-resume-pages"] == str(result.pages)
    assert preview.headers["x-resume-density"] == result.density
