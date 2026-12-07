"""Onboarding without JSON: a CV from a PDF or Word file (read by Groq, checked by the user),
and the first-run wizard's answers saved as search preferences and a schedule."""

import io
import json
import zipfile
from datetime import date, datetime, timezone
from xml.sax.saxutils import escape

import pytest

from app.core.config import get_settings
from app.ingest import runner
from app.ingest.scoring import Scorer, SearchPrefs
from app.ingest.sources import REGISTRY
from app.schemas.master_cv import MasterCVData
from app.services import cv_import, onboarding
from app.services.groq_client import LLMError
from tests.test_ingest import FakeSource, posting
from tests.test_owner import other  # noqa: F401  (fixture)
from tests.test_tailor import FakeLLM, use_llm  # noqa: F401  (fixture)

CV_LINES = [
    "ZZ Example Person", "Backend Engineer", "zz.person@example.com · Nairobi, Kenya",
    "Experience", "Senior Backend Engineer, Northwind Logistics, Mar 2021 - Present",
    "• Cut p99 tracking latency by 40% by moving hot reads to Redis.",
    "Skills: Python, PostgreSQL, Redis, Docker",
]


def docx(lines: list[str]) -> bytes:
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{escape(line)}</w:t></w:r></w:p>' for line in lines)
    xml = ('<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
           f'wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


def pdf(lines: list[str]) -> bytes:
    """A one-page PDF with these lines in Helvetica (written by hand: no WeasyPrint needed)."""
    def lit(text: str) -> str:
        text = text.replace("•", "-").replace("·", "-")
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    ops = "BT /F1 11 Tf 14 TL 50 780 Td " + " ".join(f"({lit(line)}) Tj T*" for line in lines) + " ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(ops)} >>\nstream\n{ops}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def extracted(cv: dict) -> dict:
    """What a faithful model returns for the example CV: its content without ids."""
    def item(x: dict, keys: list[str]) -> dict:
        return {**{k: x.get(k) for k in keys}, "tech": x.get("tech", []),
                "highlights": [h["text"] for h in x.get("highlights", [])]}

    b = cv["basics"]
    return {
        "basics": {k: b.get(k) for k in ("name", "headline", "email", "phone", "location", "summary")}
        | {"links": b.get("links", [])},
        "skills": cv.get("skills", []),
        "experience": [item(e, ["company", "title", "employment_type", "location", "start", "end", "summary"])
                       for e in cv["experience"]],
        "projects": [item(p, ["name", "role", "url", "start", "end", "description"]) for p in cv["projects"]],
        "education": [{k: e.get(k) for k in ("institution", "degree", "field", "location", "start", "end")}
                      | {"details": e.get("details", [])} for e in cv["education"]],
        "certifications": [{k: c.get(k) for k in ("name", "issuer", "date", "url")}
                           for c in cv.get("certifications", [])],
        "languages": cv.get("languages", []),
    }


@pytest.fixture
def groq_key(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "zz-test-key")
    get_settings.cache_clear()


# --- reading the file -----------------------------------------------------------------------


@pytest.mark.parametrize("make,name", [(docx, "cv.docx"), (pdf, "cv.pdf")])
def test_text_comes_out_of_word_and_pdf(make, name) -> None:
    text = cv_import.extract_text(name, make(CV_LINES))
    for line in ("Northwind Logistics", "p99 tracking latency by 40%", "zz.person@example.com"):
        assert line in text


@pytest.mark.parametrize("name,content,says", [
    ("cv.doc", b"\xd0\xcf\x11\xe0" + b"\0" * 100, "save it as .docx or PDF"),
    ("cv.txt", b"just some text", "PDF or a Word"),
    ("cv.pdf", b"%PDF-1.4 broken", "Couldn't read the PDF"),
    ("cv.docx", b"PK\x03\x04 broken", "Couldn't read the Word file"),
])
def test_unreadable_files_say_what_to_do(name, content, says) -> None:
    with pytest.raises(cv_import.CVFileError, match=says):
        cv_import.extract_text(name, content)


def test_a_scan_with_no_text_is_refused() -> None:
    with pytest.raises(cv_import.CVFileError, match="scanned image"):
        cv_import.extract_text("cv.pdf", pdf([" "]))


@pytest.mark.parametrize("raw,want", [
    ("2021-03", ("2021-03", False)), ("Mar 2021", ("2021-03", False)), ("September 2019", ("2019-09", False)),
    ("03/2021", ("2021-03", False)), ("2020", ("2020-01", True)), ("Present", (None, False)),
    ("sometime", (None, False)), (None, (None, False)), ("2021-13", (None, False)),
])
def test_dates_become_year_month(raw, want) -> None:
    assert cv_import.year_month(raw) == want


def test_the_models_answer_becomes_a_valid_master_cv(cv_data) -> None:
    x = cv_import.ExtractedCV.model_validate(extracted(cv_data))
    data, warnings = cv_import.to_master(x)
    cv = MasterCVData.model_validate(data)  # ids unique, dates valid
    assert [(e.company, e.title, e.start, e.end) for e in cv.experience] == [
        (e["company"], e["title"], e["start"], e.get("end")) for e in cv_data["experience"]
    ]
    assert [h.text for h in cv.experience[0].highlights] == [h["text"] for h in cv_data["experience"][0]["highlights"]]
    assert cv.experience[0].highlights[0].id == f"{cv.experience[0].id}-h1"
    assert warnings == []


def test_what_it_couldnt_read_is_left_empty_and_warned_about(cv_data) -> None:
    raw = extracted(cv_data)
    raw["basics"]["email"] = None
    raw["experience"][0]["start"] = None
    raw["experience"][1]["start"], raw["experience"][1]["end"] = "2019", "2018-05"
    raw["experience"].append({**raw["experience"][0], "start": "2015-01"})  # same company twice
    data, warnings = cv_import.to_master(cv_import.ExtractedCV.model_validate(raw))
    assert data["basics"]["email"] == "" and data["experience"][0]["start"] == ""
    assert data["experience"][-1]["id"] == data["experience"][0]["id"] + "-2"
    assert data["experience"][1]["end"] is None
    text = " ".join(warnings)
    for says in ("No email", "no start date", "month is set to January", "end date was before the start"):
        assert says in text


# --- the upload -----------------------------------------------------------------------------


async def test_upload_a_word_cv_check_it_and_save_it(other, use_llm, groq_key, cv_data) -> None:
    fake = use_llm(FakeLLM(extracted(cv_data)))
    files = {"file": ("My CV.docx", docx(CV_LINES), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}
    r = await other.post("/cv/import", files=files)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["warnings"] == [] and body["tokens"] == 150 and "cv_import_v2" in body["model"]
    assert "Northwind Logistics" in fake.calls[0][1]["content"]  # the file's text went to the model
    assert (await other.get("/cv/versions")).json() == []  # nothing saved yet
    # The user checks it in the form and saves it as their first version.
    r = await other.post("/cv", json={"label": "From My CV.docx", "data": body["data"]})
    assert r.status_code == 201 and r.json()["version"] == 1


async def test_upload_errors(other, use_llm, groq_key, monkeypatch) -> None:
    use_llm(FakeLLM(LLMError("Groq call failed: boom")))
    r = await other.post("/cv/import", files={"file": ("cv.png", b"\x89PNG....", "image/png")})
    assert r.status_code == 422 and "PDF or a Word" in r.json()["detail"]
    r = await other.post("/cv/import", files={"file": ("cv.pdf", pdf(CV_LINES), "application/pdf")})
    assert r.status_code == 502 and "boom" in r.json()["detail"]
    big = b"%PDF" + b"0" * cv_import.MAX_BYTES
    assert (await other.post("/cv/import", files={"file": ("cv.pdf", big, "application/pdf")})).status_code == 413
    monkeypatch.setenv("GROQ_API_KEY", "")
    get_settings.cache_clear()
    r = await other.post("/cv/import", files={"file": ("cv.pdf", pdf(CV_LINES), "application/pdf")})
    assert r.status_code == 400 and "Groq key" in r.json()["detail"]


# --- the wizard -----------------------------------------------------------------------------


def test_level_and_keywords_from_plain_answers(cv_data) -> None:
    cv = MasterCVData.model_validate(cv_data)
    years = onboarding.years_of_experience(cv, date(2026, 12, 1))
    assert years > 0
    assert onboarding.suggested_levels(1) == ["junior"] and onboarding.suggested_levels(12) == ["senior", "lead"]
    assert onboarding.title_keywords(["Senior Data Analyst", "BI Developer II", "C# Engineer"]) == [
        "data", "analyst", "bi", "developer", "c#", "engineer"
    ]


async def test_a_new_user_needs_the_wizard_until_they_answer_it(other, cv_data) -> None:
    first = (await other.get("/settings/onboarding")).json()
    assert first["needed"] is True and first["cv_version"] is None and first["suggested"]["titles"] == []

    await other.post("/cv", json={"label": "zz", "data": cv_data})
    got = (await other.get("/settings/onboarding")).json()
    assert got["needed"] is False and got["cv_version"] == 1
    assert got["suggested"]["titles"] == list(dict.fromkeys(e["title"] for e in cv_data["experience"][:3]))
    assert got["suggested"]["levels"]

    answers = {"titles": ["Data Analyst", " BI Developer ", "Data Analyst"], "levels": ["mid"],
               "remote_only": True, "onsite_locations": [],
               "companies": {"greenhouse": [{"slug": "zz-acme"}]}}
    r = await other.post("/settings/onboarding", json=answers)
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved["sources"] == [*onboarding.BOARDS, "greenhouse"]  # remote only: no Kenya board, no mailbox
    values, source = saved["settings"]["values"], saved["settings"]["source"]
    assert values["search"]["target_titles"] == ["Data Analyst", "BI Developer"]
    assert values["search"]["remote_only"] is True and values["search"]["threshold"] == onboarding.DEFAULT_THRESHOLD
    assert values["ingestion"]["search_terms"] == ["data analyst", "bi developer"]
    assert values["ingestion"]["title_keywords"] == ["data", "analyst", "bi", "developer"]
    assert values["companies"]["greenhouse"] == [{"slug": "zz-acme", "name": None}]
    assert source["search"] == source["companies"] == source["schedule.sources"] == "saved"
    # Asked again, the wizard starts from what was saved.
    again = (await other.get("/settings/onboarding")).json()["suggested"]
    assert again["titles"] == ["Data Analyst", "BI Developer"] and again["remote_only"] is True

    bad = await other.post("/settings/onboarding", json={**answers, "titles": [], "levels": []})
    assert bad.status_code == 422


@pytest.mark.parametrize("location,remote,places,remote_only,outcome", [
    ("Berlin, Germany (on-site)", False, [], False, "filtered"),
    ("Berlin, Germany (on-site)", False, ["Berlin"], False, "kept"),
    ("Berlin, Germany (on-site)", False, ["berlin"], True, "rejected"),
    ("Nairobi, Kenya (hybrid)", False, [], False, "kept"),
    ("Nairobi, Kenya (hybrid)", False, [], True, "rejected"),
    ("Remote, worldwide", True, [], True, "kept"),
    ("Remote, worldwide", True, ["Berlin"], False, "kept"),
])
def test_where_you_can_work_decides_which_jobs_are_kept(location, remote, places, remote_only, outcome) -> None:
    now = datetime.now(timezone.utc)
    values = runner.to_job_values(posting(1, title="Data Engineer", location=location, remote=remote), "fake")
    prefs = SearchPrefs(onsite_locations=places, remote_only=remote_only)
    runner.allow_onsite_in(values, prefs.onsite_locations)
    if runner.filter_reason(values, now):
        got = "filtered"
    else:
        got = "rejected" if Scorer(prefs, None).hard_reasons(values, now) else "kept"
    assert got == outcome, values["ingest_meta"]


async def test_from_invite_to_a_filled_queue_without_json(other, use_llm, groq_key, cv_data, monkeypatch) -> None:
    """A new user: upload a CV, check and save it, answer the wizard, start the first run."""
    use_llm(FakeLLM(extracted(cv_data)))  # also routes the run through the test session
    found = [posting(1, title="Backend Engineer", location="Remote, worldwide", remote=True,
                     description="<p>Python, PostgreSQL and Redis.</p>")]
    calls: list[str] = []

    def board(name):
        def make():
            calls.append(name)
            return FakeSource(name, found if name == "remotive" else [])
        return make

    for name in [*onboarding.BOARDS, *onboarding.LOCAL_BOARDS]:
        monkeypatch.setitem(REGISTRY, name, board(name))

    assert (await other.get("/settings/onboarding")).json()["needed"] is True
    imported = (await other.post("/cv/import", files={"file": ("cv.pdf", pdf(CV_LINES), "application/pdf")})).json()
    assert (await other.post("/cv", json={"label": "From cv.pdf", "data": imported["data"]})).status_code == 201
    suggested = (await other.get("/settings/onboarding")).json()["suggested"]
    r = await other.post("/settings/onboarding", json={**suggested, "remote_only": False})
    assert r.status_code == 200, r.text

    r = await other.post("/ingest/run")  # no sources named: the wizard's
    assert r.status_code == 202, r.text
    assert sorted(calls) == sorted([*onboarding.BOARDS, *onboarding.LOCAL_BOARDS])
    [job] = (await other.get("/jobs")).json()["items"]
    assert job["title"] == "Backend Engineer" and job["status"] == "queued", job
