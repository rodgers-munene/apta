"""ATS check: the PDF's text layer has everything on the resume, in reading order."""

import copy
import io

import pytest
from pypdf import PdfReader

from app.services import ats, pdf
from tests.test_pdf import SAMPLE, long_view, needs_weasyprint


@pytest.fixture
def view() -> dict:
    return copy.deepcopy(SAMPLE)


def _pdf(view: dict, page_size="A4") -> bytes:
    return pdf.fit_layout(view, page_size).document.write_pdf()


# --- matching rules (plain text, no WeasyPrint) -----------------------------------

def _text(view: dict) -> str:
    """The resume's text in reading order, as an ideal extractor would return it."""
    return "\n".join(value for _, value in ats.expected_items(view))


def test_expected_items_follow_the_page(view):
    items = ats.expected_items(view)
    assert items[0] == ("name", "Alex Rivera")
    headings = [v for label, v in items if label == "heading"]
    assert headings == ["Summary", "Experience", "Projects", "Skills", "Education", "Certifications"]
    labels = [label for label, _ in items]
    assert labels.index("experience 'Northwind Logistics' bullet 1") < labels.index("experience 'BrightPay' bullet 1")
    assert ("skills", "Languages:") in items


def test_ideal_text_passes(view):
    assert ats.check_text(_text(view), view, ["Kafka", "event-driven"]).ok


def test_case_whitespace_and_dashes_dont_matter(view):
    text = _text(view).upper().replace(" ", "\n  ").replace("-", "–")
    report = ats.check_text(text, view)
    assert report.ok, report


def test_missing_text_is_reported(view):
    text = _text(view).replace("Mentor four engineers", "")
    report = ats.check_text(text, view)
    assert not report.ok
    assert report.missing == ["experience 'Northwind Logistics' bullet 3: 'Mentor four engineers and run a design-review process for...'"]


def test_out_of_order_text_is_reported(view):
    # Dates read before the role they belong to (e.g. floated or absolutely placed).
    first = view["experience"][0]
    text = _text(view).replace(first["dates"], "").replace(first["title"], f"{first['dates']}\n{first['title']}", 1)
    report = ats.check_text(text, view)
    assert report.out_of_order == [f"experience 'Northwind Logistics': '{first['dates']}'"]


def test_keywords_match_whole_words(view):
    text = _text(view)
    report = ats.check_text(text, view, ["kafka", "GitHub  Actions", "Go", "Rust", "Postgre"])
    assert report.missing_keywords == ["Rust", "Postgre"]
    assert report.ok  # wording, not the PDF: only a warning
    assert report.warnings() == ["ATS check: matched keywords not in the PDF text: Rust, Postgre"]


def test_warnings_are_short(view):
    report = ats.AtsReport(missing=[f"item {i}" for i in range(8)])
    [w] = report.warnings()
    assert w.endswith("item 4 (and 3 more)")


# --- real PDFs --------------------------------------------------------------------

def test_sample_pdf_passes():
    needs_weasyprint()
    view = copy.deepcopy(SAMPLE)
    report = ats.check_pdf(_pdf(view), view, ["Kafka", "PostgreSQL", "GitHub Actions"])
    assert report == ats.AtsReport(), report


@pytest.mark.parametrize("page_size", ["A4", "Letter"])
def test_multi_page_pdf_passes(page_size):
    needs_weasyprint()
    view = long_view(copy.deepcopy(SAMPLE), 3)
    data = _pdf(view, page_size)
    assert len(PdfReader(io.BytesIO(data)).pages) > 1
    assert ats.check_pdf(data, view).ok


def test_wrapped_heading_keeps_dates_after_it():
    """A heading too long for one line: the dates must not be read mid-heading."""
    needs_weasyprint()
    view = copy.deepcopy(SAMPLE)
    view["education"][0]["institution"] = "The University of Texas at Austin, Cockrell School of Engineering (UT)"
    report = ats.check_pdf(_pdf(view), view)
    assert report.ok, report


def test_unextractable_text_fails():
    """Text the PDF doesn't carry as text (e.g. drawn as an image) is missing."""
    needs_weasyprint()
    view = copy.deepcopy(SAMPLE)
    data = _pdf(view)
    view["experience"][0]["bullets"].append("A bullet that never made it into the PDF.")
    report = ats.check_pdf(data, view)
    assert report.missing == ["experience 'Northwind Logistics' bullet 5: 'A bullet that never made it into the PDF.'"]


def test_write_resume_pdf_reports_ats_problems(tmp_path):
    needs_weasyprint()
    view = copy.deepcopy(SAMPLE)
    result = pdf.write_resume_pdf(view, tmp_path / "r.pdf", filename="r.pdf", keywords=["Kafka", "Rust"])
    assert result.ats.ok and result.ats.missing_keywords == ["Rust"]
    assert result.warnings == ["ATS check: matched keywords not in the PDF text: Rust"]
