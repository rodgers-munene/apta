"""Resume template: renders the view model, stays ATS-friendly, fits one page."""

import copy
import json
import re
import uuid

import pytest
from jinja2 import UndefinedError

from app.models import TailoredDraft
from app.services.render import render_resume_html
from tests.conftest import BACKEND_DIR

SAMPLE = json.loads((BACKEND_DIR / "data" / "sample_resume.json").read_text())


@pytest.fixture
def view() -> dict:
    return copy.deepcopy(SAMPLE)


def test_renders_every_section(view):
    html = render_resume_html(view)
    for heading in ("Summary", "Experience", "Projects", "Skills", "Education", "Certifications"):
        assert f"<h2>{heading}</h2>" in html
    assert "Northwind Logistics" in html and "Mar 2022 - Present" in html
    assert "40,000 daily shipments" in html
    assert '<a class="item" href="https://github.com/example">github.com/example</a>' in html
    assert "size: A4;" in html and '<body class="normal">' in html


def test_ats_friendly_markup(view):
    html = render_resume_html(view).lower()
    for tag in ("<table", "<img", "<svg", "<i ", "<script", "<iframe"):
        assert tag not in html
    # One <h1> (the name) and standard section headings.
    assert html.count("<h1>") == 1


def test_empty_sections_are_left_out(view):
    view |= {"projects": [], "certifications": [], "summary": None, "headline": None}
    html = render_resume_html(view)
    assert "<h2>Projects</h2>" not in html and "<h2>Certifications</h2>" not in html
    assert "<h2>Summary</h2>" not in html and 'class="headline"' not in html


def test_text_is_escaped(view):
    view["experience"][0]["bullets"][0] = "Cut p99 <script>alert(1)</script> & more"
    html = render_resume_html(view)
    assert "<script>alert" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; more" in html


def test_missing_field_fails_loudly(view):
    del view["experience"][0]["dates"]
    with pytest.raises(UndefinedError):
        render_resume_html(view)


def test_page_size_and_density(view):
    html = render_resume_html(view, page_size="Letter", density="compact")
    assert "size: Letter;" in html and '<body class="compact">' in html


def _pages(html: str) -> int:
    try:
        import weasyprint  # noqa: F401
    except OSError:  # Pango/Cairo missing (e.g. outside the api container)
        pytest.skip("WeasyPrint system libraries not installed; run in the api container")
    from app.services.pdf import count_pages

    return count_pages(html)


def test_sample_fits_one_page(view):
    assert _pages(render_resume_html(view)) == 1
    assert _pages(render_resume_html(view, page_size="Letter")) == 1


def test_compact_density_fits_more(view):
    # Pad the sample until the normal density spills onto a second page.
    extra = [f"Delivered improvement number {i} to the platform's reliability and developer tooling." for i in range(4)]
    for job in view["experience"]:
        job["bullets"] = job["bullets"] + extra[: 5 - len(job["bullets"]) + 1]
    view["projects"] *= 3
    view["education"][0]["details"] = ["Relevant coursework: " + ", ".join(["Distributed Systems"] * 8)]
    normal, compact = _pages(render_resume_html(view)), _pages(render_resume_html(view, density="compact"))
    assert normal > 1, "test data should overflow the normal layout"
    assert compact == 1


def test_contact_separators_have_no_stray_pipes(view):
    view["contact"] = []
    html = render_resume_html(view)
    contact = re.search(r'<p class="contact">(.*?)</p>', html, re.S).group(1)
    assert not contact.strip().startswith('<span class="sep">')


# --- view model from CV + draft --------------------------------------------------

from app.schemas.master_cv import MasterCVData, SpokenLanguage  # noqa: E402
from app.schemas.tailoring import TailoredContent  # noqa: E402
from app.services.render import (  # noqa: E402
    RenderError,
    RenderOptions,
    build_view,
    format_range,
    link_text,
)
from tests.test_tailor import FakeLLM, cv, drafts, good_output, make_job, use_llm  # noqa: E402,F401  (fixtures)


@pytest.fixture
def example_cv(cv_data) -> MasterCVData:
    return MasterCVData.model_validate(cv_data)


def _content(**overrides) -> TailoredContent:
    return TailoredContent.model_validate(good_output(**overrides))


def test_format_helpers():
    assert format_range("2022-03", None, open_ended=True) == "Mar 2022 - Present"
    assert format_range("2019-06", "2022-02", open_ended=True) == "Jun 2019 - Feb 2022"
    assert format_range("2023-01", None, open_ended=False) == "Jan 2023"
    assert format_range("2023-01", "2023-01", open_ended=False) == "Jan 2023"
    assert format_range(None, None, open_ended=True) is None
    assert format_range("Fall 2015", "2019", open_ended=False) == "Fall 2015 - 2019"
    assert link_text("https://www.linkedin.com/in/example/") == "linkedin.com/in/example"


def test_view_takes_facts_from_cv_and_words_from_draft(example_cv):
    view = build_view(example_cv, _content())
    northwind, brightpay = view["experience"]
    assert northwind == {
        "title": "Senior Backend Engineer", "company": "Northwind Logistics", "location": "Remote",
        "dates": "Mar 2022 - Present",
        "bullets": ["Rebuilt shipment-tracking ingestion on Kafka.", "Mentored four engineers."],
    }
    assert brightpay["dates"] == "Jun 2019 - Feb 2022"
    assert view["summary"] == "Backend engineer focused on PostgreSQL and event pipelines."
    assert view["contact"] == ["alex.rivera@example.com", "+1 555 010 0199", "Remote"]
    assert view["links"][1]["text"] == "linkedin.com/in/example"
    assert "email" not in view  # contact is a flat list for the template
    render_resume_html(view)  # StrictUndefined: every field the template uses exists


def test_sections_follow_cv_order(example_cv):
    out = good_output()
    out["experience"].reverse()
    view = build_view(example_cv, TailoredContent.model_validate(out))
    assert [e["company"] for e in view["experience"]] == ["Northwind Logistics", "BrightPay"]


def test_projects_resolved(example_cv):
    content = _content(projects=[{"ref_id": "pgwatch-lite", "bullets": [
        {"text": "Built a query-plan regression detector.", "source_ids": ["pgwatch-adoption"], "keywords_used": []}]}])
    [p] = build_view(example_cv, content)["projects"]
    assert p["name"] == "pgwatch-lite" and p["role"] == "Author" and p["dates"] == "Jan 2023"
    assert p["url_text"] == "github.com/example/pgwatch-lite" and p["tech"] == ["Go", "PostgreSQL"]


def test_role_removed_by_reviewer_is_left_out(example_cv):
    out = good_output()
    out["experience"] = out["experience"][:1]
    view = build_view(example_cv, TailoredContent.model_validate(out))
    assert [e["company"] for e in view["experience"]] == ["Northwind Logistics"]


def test_unknown_ref_id_is_an_error(example_cv):
    out = good_output()
    out["experience"][0]["ref_id"] = "acme"
    with pytest.raises(RenderError, match="'acme' is not in the CV"):
        build_view(example_cv, TailoredContent.model_validate(out))


def test_emphasized_skills_come_first_without_duplicates(example_cv):
    view = build_view(example_cv, _content(skills_to_emphasize=["Kafka", "postgresql", "Kafka", "Go"]))
    first, *rest = view["skills"]
    assert first == {"category": "Key Skills", "items": ["Kafka", "postgresql", "Go"]}
    flat = [s.lower() for g in rest for s in g["items"]]
    assert "kafka" not in flat and "postgresql" not in flat and "go" not in flat
    assert {"category": "Languages", "items": ["Python", "TypeScript", "SQL"]} in rest


def test_skill_groups_can_be_omitted(example_cv):
    view = build_view(example_cv, _content(skills_to_emphasize=[]),
                      RenderOptions(omit_skill_groups={"infrastructure"}))
    assert [g["category"] for g in view["skills"]] == ["Languages", "Backend", "Data"]


# --- GET /drafts/{id}/preview ----------------------------------------------------

async def _draft_id(client, session, use_llm, output=None) -> str:
    use_llm(FakeLLM(output or good_output()))
    job_id = await make_job(client)
    assert (await client.post(f"/jobs/{job_id}/tailor")).status_code == 202
    [d] = await drafts(session, job_id)
    return str(d.id)


async def test_preview_renders_draft(client, session, cv, use_llm):
    draft_id = await _draft_id(client, session, use_llm)
    r = await client.get(f"/drafts/{draft_id}/preview", params={"density": "normal", "page_size": "Letter"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "Northwind Logistics" in r.text and "Mar 2022 - Present" in r.text
    assert "Rebuilt shipment-tracking ingestion on Kafka." in r.text
    assert "size: Letter;" in r.text


async def test_preview_uses_reviewer_edits(client, session, cv, use_llm):
    draft_id = await _draft_id(client, session, use_llm)
    d = await session.get(TailoredDraft, uuid.UUID(draft_id))
    edited = copy.deepcopy(d.content)
    edited["summary"] = "Edited by the reviewer."
    d.content = edited
    await session.flush()
    r = await client.get(f"/drafts/{draft_id}/preview", params={"density": "normal"})
    assert "Edited by the reviewer." in r.text


async def test_preview_uses_the_drafts_cv_version(client, session, cv, cv_data, use_llm):
    draft_id = await _draft_id(client, session, use_llm)
    newer = copy.deepcopy(cv_data)
    newer["experience"][0]["company"] = "Renamed Co"
    assert (await client.post("/cv", json={"label": "v2", "data": newer})).status_code == 201
    r = await client.get(f"/drafts/{draft_id}/preview", params={"density": "normal"})
    assert "Northwind Logistics" in r.text and "Renamed Co" not in r.text


async def test_preview_broken_edit_is_422(client, session, cv, use_llm):
    draft_id = await _draft_id(client, session, use_llm)
    d = await session.get(TailoredDraft, uuid.UUID(draft_id))
    edited = copy.deepcopy(d.content)
    edited["experience"][0]["ref_id"] = "acme"
    d.content = edited
    await session.flush()
    r = await client.get(f"/drafts/{draft_id}/preview", params={"density": "normal"})
    assert r.status_code == 422 and "'acme' is not in the CV" in r.json()["detail"]


async def test_preview_unknown_draft_is_404(client):
    r = await client.get(f"/drafts/{uuid.uuid4()}/preview")
    assert r.status_code == 404


async def test_preview_auto_density_reports_pages(client, session, cv, use_llm):
    _pages("<p>x</p>")  # skips when WeasyPrint's libraries are missing
    draft_id = await _draft_id(client, session, use_llm)
    r = await client.get(f"/drafts/{draft_id}/preview")
    assert r.status_code == 200
    assert r.headers["x-resume-density"] == "normal" and r.headers["x-resume-pages"] == "1"


# --- spoken languages and French drafts -----------------------------------------

def test_spoken_languages_get_their_own_section(example_cv):
    cv = example_cv.model_copy(update={"languages": [
        SpokenLanguage(language="English", fluency="Native"), SpokenLanguage(language="French"),
    ]})
    view = build_view(cv, _content())
    assert view["languages"] == ["English (Native)", "French"]
    html = render_resume_html(view)
    assert "<h2>Languages</h2>" in html and "English (Native), French" in html


def test_french_draft_translates_headings_and_dates(example_cv):
    view = build_view(example_cv, _content(skills_to_emphasize=["Kafka"]), RenderOptions(language="fr"))
    assert view["experience"][0]["dates"] == "mars 2022 - aujourd'hui"
    assert view["experience"][1]["dates"] == "juin 2019 - févr. 2022"
    assert view["skills"][0]["category"] == "Compétences clés"
    assert view["experience"][0]["company"] == "Northwind Logistics"  # CV facts stay as written
    html = render_resume_html(view)
    assert '<html lang="fr">' in html
    for heading in ("Profil", "Expérience professionnelle", "Compétences", "Formation"):
        assert f"<h2>{heading}</h2>" in html
    assert "<h2>Experience</h2>" not in html
