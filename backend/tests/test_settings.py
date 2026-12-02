"""The settings store: saved values over .env over defaults, resets, the API, and the worker's clock."""

import json
from datetime import datetime, timedelta, timezone

import groq
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.api.routes import settings as routes
from app.core.config import get_settings
from app.ingest.alerts.mailbox import Mailbox
from app.ingest.schedule import due_slot, next_runs
from app.ingest.scoring import load_prefs
from app.ingest.sources.companies import load_companies
from app.models import AppSetting
from app.services import settings_store
from tests.test_alerts import FakeIMAP

FAKE_KEY = "gsk-test-not-a-real-key"


@pytest.fixture
def files(tmp_path, monkeypatch):
    """search.json and companies.json in a temp dir; write to them as needed."""
    search, companies = tmp_path / "search.json", tmp_path / "companies.json"
    monkeypatch.setenv("INGEST_SEARCH_FILE", str(search))
    monkeypatch.setenv("INGEST_COMPANIES_FILE", str(companies))
    get_settings.cache_clear()
    yield search, companies
    get_settings.cache_clear()


async def test_get_reports_values_sources_and_fallbacks(client: AsyncClient, files) -> None:
    r = await client.get("/settings")
    assert r.status_code == 200, r.text
    body = r.json()
    env = get_settings.env()
    assert body["values"]["schedule"]["first_hour"] == env.ingest_first_hour
    assert body["values"]["ingestion"]["title_keywords"] == [
        k.strip() for k in env.ingest_title_keywords.split(",") if k.strip()
    ]
    assert body["values"] == body["fallback"]  # nothing saved yet
    assert body["source"]["search"] == "default" and body["source"]["companies"] == "default"
    assert set(body["source"].values()) <= {"env", "default"}
    assert body["updated_at"] == {} and body["warnings"] == []


async def test_env_value_is_marked_env(client: AsyncClient, monkeypatch) -> None:
    monkeypatch.setenv("INGEST_FIRST_HOUR", "4")
    monkeypatch.delenv("INGEST_EVERY_HOURS", raising=False)
    get_settings.cache_clear()
    body = (await client.get("/settings")).json()
    assert body["values"]["schedule"]["first_hour"] == 4
    assert body["source"]["schedule.first_hour"] == "env"


async def test_patch_saves_applies_and_resets(client: AsyncClient, session) -> None:
    r = await client.patch(
        "/settings",
        json={"schedule": {"first_hour": 2, "sources": ["sample", "sample"]},
              "ingestion": {"title_keywords": [" python ", "", "go"]}},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["values"]["schedule"]["first_hour"] == 2 and body["source"]["schedule.first_hour"] == "saved"
    assert body["values"]["schedule"]["sources"] == ["sample"]
    assert "schedule.first_hour" in body["updated_at"]
    s = get_settings()  # the sync callers see it at once
    assert s.ingest_first_hour == 2 and s.ingest_source_list == ["sample"]
    assert s.ingest_title_keyword_list == ["python", "go"]

    r = await client.patch("/settings", json={"schedule": {"first_hour": None}})
    body = r.json()
    assert body["values"]["schedule"]["first_hour"] == body["fallback"]["schedule"]["first_hour"]
    assert body["source"]["schedule.first_hour"] != "saved"
    assert body["values"]["schedule"]["sources"] == ["sample"]  # left out = unchanged
    assert get_settings().ingest_first_hour == get_settings.env().ingest_first_hour

    await client.patch("/settings", json={"ingestion": None, "schedule": None})  # whole groups
    keys = set(await session.scalars(select(AppSetting.key)))
    assert not {k for k in keys if k.startswith(("schedule.", "ingestion."))}


@pytest.mark.parametrize(
    ("patch", "loc"),
    [
        ({"schedule": {"first_hour": 24}}, "body.schedule.first_hour"),
        ({"schedule": {"every_hours": 0}}, "body.schedule.every_hours"),
        ({"schedule": {"sources": ["nope"]}}, "body.schedule.sources"),
        ({"ingestion": {"search_terms": ["a,b"]}}, "body.ingestion.search_terms"),
        ({"resume": {"page_size": "A5"}}, "body.resume.page_size"),
        ({"alerts": {"label": ""}}, "body.alerts.label"),
        ({"schedule": {"colour": "red"}}, "body.schedule.colour"),
        ({"search": {"threshold": 101}}, "body.search.threshold"),
        ({"companies": {"lever": [{"slug": "has space"}]}}, "body.companies.lever.0.slug"),
        ({"secrets": {"groq_api_key": "x"}}, "body.secrets"),
    ],
)
async def test_patch_errors_name_the_field(client: AsyncClient, session, patch, loc) -> None:
    r = await client.patch("/settings", json=patch)
    assert r.status_code == 422
    assert loc in [e["loc"] for e in r.json()["detail"]], r.json()
    assert (await session.scalars(select(AppSetting))).first() is None  # nothing saved


async def test_search_document_saved_then_back_to_file(client: AsyncClient, files) -> None:
    search, _ = files
    search.write_text(json.dumps({"_comment": "x", "threshold": 40}))
    body = (await client.get("/settings")).json()
    assert body["values"]["search"]["threshold"] == 40 and body["source"]["search"] == "file"

    body = (await client.patch("/settings", json={"search": {"threshold": 70, "levels": ["senior"]}})).json()
    assert body["values"]["search"]["threshold"] == 70 and body["source"]["search"] == "saved"
    assert body["fallback"]["search"]["threshold"] == 40
    assert load_prefs().threshold == 70 and load_prefs(search).threshold == 40

    body = (await client.patch("/settings", json={"search": None})).json()
    assert body["values"]["search"]["threshold"] == 40 and load_prefs().threshold == 40


async def test_invalid_search_file_is_a_warning(client: AsyncClient, files) -> None:
    files[0].write_text("{not json")
    body = (await client.get("/settings")).json()
    assert body["source"]["search"] == "default" and "search.json is invalid" in body["warnings"][0]


async def test_companies_saved_are_watched(client: AsyncClient, files) -> None:
    _, companies = files
    companies.write_text(json.dumps({"greenhouse": ["gitlab"]}))
    assert load_companies("greenhouse") == [{"slug": "gitlab", "name": "Gitlab"}]
    r = await client.patch(
        "/settings", json={"companies": {"lever": [{"slug": "zz-acme", "name": "ZZ Acme"}], "ashby": [{"slug": "zz-b"}]}}
    )
    assert r.json()["values"]["companies"]["greenhouse"] == []
    assert load_companies("greenhouse") == []
    assert load_companies("lever") == [{"slug": "zz-acme", "name": "ZZ Acme"}]
    assert load_companies("ashby") == [{"slug": "zz-b", "name": "Zz B"}]


async def test_import_files_once(session, user, files) -> None:
    search, companies = files
    search.write_text(json.dumps({"threshold": 33}))
    companies.write_text("[]")  # invalid: not imported, not marked, retried later
    assert await settings_store.import_files(session) == ["search"]
    saved = await settings_store.refresh(session)
    assert saved.values["search"]["threshold"] == 33 and "companies" not in saved.values
    assert await session.get(AppSetting, (user.id, "_imported.search")) is not None
    assert await session.get(AppSetting, (user.id, "_imported.companies")) is None

    await session.delete(await session.get(AppSetting, (user.id, "search")))  # reset on the page
    companies.write_text(json.dumps({"workable": ["zz-flosum"]}))
    assert await settings_store.import_files(session) == ["companies"]  # search isn't imported again
    saved = await settings_store.refresh(session)
    assert "search" not in saved.values and saved.values["companies"]["workable"] == [{"slug": "zz-flosum", "name": None}]


async def test_saved_value_that_no_longer_validates_is_ignored(session) -> None:
    session.add_all([AppSetting(key="schedule.sources", value=["removed-source"]),
                     AppSetting(key="schedule.first_hour", value=5), AppSetting(key="bogus.key", value=1)])
    await session.flush()
    saved = await settings_store.refresh(session)
    assert saved.values == {"schedule.first_hour": 5}
    assert len(saved.warnings) == 2 and get_settings().ingest_first_hour == 5


async def test_refresh_failure_keeps_the_last_values() -> None:
    get_settings.apply({"ingest_first_hour": 9}, {})

    def broken():
        raise RuntimeError("db down")

    assert await settings_store.refresh_with(broken) is False  # type: ignore[arg-type]
    assert get_settings().ingest_first_hour == 9


async def test_secrets_say_set_never_the_value(client: AsyncClient, monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", FAKE_KEY)
    monkeypatch.setenv("ALERTS_IMAP_PASSWORD", "")
    get_settings.cache_clear()
    body = (await client.get("/settings/secrets")).json()
    assert body["groq"] == {"own_key": False, "source": "shared", "daily_tokens": None, "used_24h": 0}
    assert body["imap"]["password_set"] is False and body["imap"]["source"] == "none"
    for path in ("/settings/secrets", "/settings", "/settings/schedule"):
        assert FAKE_KEY not in (await client.get(path)).text


async def test_groq_check(client: AsyncClient, monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "")
    get_settings.cache_clear()
    assert (await client.post("/settings/test/groq")).json()["ok"] is False

    monkeypatch.setenv("GROQ_API_KEY", FAKE_KEY)
    get_settings.cache_clear()

    class Models:
        fail = False

        async def retrieve(self, model):
            if Models.fail:
                raise RuntimeError(f"bad key {FAKE_KEY}")
            return type("M", (), {"id": model})()

    class FakeGroq:
        def __init__(self, **kw):
            self.models = Models()

    monkeypatch.setattr(groq, "AsyncGroq", FakeGroq)
    body = (await client.post("/settings/test/groq")).json()
    assert body["ok"] is True and get_settings().groq_model in body["detail"]
    Models.fail = True
    body = (await client.post("/settings/test/groq")).json()
    assert body["ok"] is False and FAKE_KEY not in body["detail"] and "•••" in body["detail"]


async def test_imap_check(client: AsyncClient, monkeypatch) -> None:
    monkeypatch.setenv("ALERTS_IMAP_HOST", "")
    get_settings.cache_clear()
    body = (await client.post("/settings/test/imap")).json()
    assert body["ok"] is False and "No alerts mailbox" in body["detail"]

    box = Mailbox("h", "u", "right", "apta-alerts", connect=lambda h, p: FakeIMAP({"1": b"", "2": b""}))
    monkeypatch.setattr(routes, "mailbox_from_settings", lambda: box)
    body = (await client.post("/settings/test/imap")).json()
    assert body["ok"] is True and "2 message" in body["detail"]

    bad = Mailbox("h", "u", "wrong-secret", "apta-alerts", connect=lambda h, p: FakeIMAP({}))
    monkeypatch.setattr(routes, "mailbox_from_settings", lambda: bad)
    body = (await client.post("/settings/test/imap")).json()
    assert body["ok"] is False and "login failed" in body["detail"] and "wrong-secret" not in body["detail"]


async def test_schedule_endpoint(client: AsyncClient) -> None:
    await client.patch("/settings", json={"schedule": {"sources": [], "first_hour": 0, "every_hours": 6,
                                                       "utc_offset_hours": 3}})
    body = (await client.get("/settings/schedule")).json()
    assert body["run_hours"] == [0, 6, 12, 18] and body["next_runs"] == []

    await client.patch("/settings", json={"schedule": {"sources": ["sample"], "every_hours": 8}})
    body = (await client.get("/settings/schedule", params={"n": 4})).json()
    assert body["sources"] == ["sample"] and body["run_hours"] == [0, 8, 16]
    assert len(body["next_runs"]) == 4
    assert all(int(r["local"][11:13]) in (0, 8, 16) and r["local"].endswith(":00") for r in body["next_runs"])
    scheduled = {s["name"] for s in (await client.get("/ingest/sources")).json() if s["scheduled"]}
    assert scheduled == {"sample"}


def test_next_runs_and_due_slot() -> None:
    sched = dict(first_hour=0, every_hours=6, utc_offset_hours=3)
    t = datetime(2026, 11, 20, 2, 30, tzinfo=timezone.utc)  # 05:30 local
    assert [r.hour for r in next_runs(t, 3, **sched)] == [3, 9, 15]  # 06:00, 12:00, 18:00 local

    slot = datetime(2026, 11, 20, 3, 0, tzinfo=timezone.utc)
    assert due_slot(slot - timedelta(seconds=50), slot + timedelta(seconds=5), **sched) == slot
    assert due_slot(slot - timedelta(seconds=50), slot - timedelta(seconds=1), **sched) is None
    assert due_slot(slot, slot + timedelta(seconds=60), **sched) is None  # strictly after the last check
    # A schedule change never fires a slot from hours ago: only (prev, now] counts.
    later = dict(first_hour=1, every_hours=24, utc_offset_hours=3)  # 01:00 local = 22:00 UTC
    assert due_slot(slot, slot + timedelta(seconds=60), **later) is None


def test_mailbox_check_opens_the_label_read_only() -> None:
    fake = FakeIMAP({"1": b"", "2": b"", "3": b""})
    assert Mailbox("h", "u", "right", "apta-alerts", connect=lambda h, p: fake).check() == 3
    assert ("select", '"apta-alerts"', True) in fake.calls and fake.calls[-1] == ("logout",)


# --- previews and checks for the Settings page -----------------------------------------------


async def test_search_preview_rescores_recent_ingested_jobs(client: AsyncClient, session) -> None:
    from app.models import Job

    session.add_all([
        Job(title="ZZ Senior Python Engineer", company="ZZ Preview A", description="Python, Django, PostgreSQL",
            source="sample", source_url="https://zz.example/preview-a", ingest_meta={"remote_eligible": True}),
        Job(title="ZZ Sales Engineer", company="ZZ Preview B", description="Sell things",
            source="sample", source_url="https://zz.example/preview-b", ingest_meta={}),
        Job(title="ZZ Manual Python Engineer", company="ZZ Preview C", description="Python",
            source="manual", source_url="https://zz.example/preview-c"),
    ])
    await session.flush()
    r = await client.post("/settings/search/preview", json={"threshold": 50})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["days"] == 7 and body["jobs"] >= 2 and body["hard_filtered"] == 0
    assert len(body["scores"]) == body["jobs"] and body["scores"] == sorted(body["scores"], reverse=True)

    body = (await client.post("/settings/search/preview", json={"blocked_titles": ["sales"]})).json()
    assert body["hard_filtered"] >= 1 and len(body["scores"]) == body["jobs"] - body["hard_filtered"]
    assert (await client.post("/settings/search/preview", json={"threshold": 300})).status_code == 422


@pytest.fixture
def board_http():
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        if "zz-missing" in request.url.path:
            return httpx.Response(404)
        return httpx.Response(200, json={"jobs": [
            {"id": 1, "title": "ZZ Engineer", "company_name": "ZZ Board Co", "absolute_url": "https://zz.example/1",
             "content": "", "updated_at": "2026-11-19T10:00:00Z", "location": {"name": "Remote"}},
        ]})

    async def override():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            yield http

    from app.main import app

    app.dependency_overrides[routes.get_http] = override
    yield
    app.dependency_overrides.pop(routes.get_http, None)


async def test_company_check(client: AsyncClient, board_http) -> None:
    body = (await client.post("/settings/companies/check", json={"platform": "greenhouse", "slug": "zz-co"})).json()
    assert body == {"ok": True, "jobs": 1, "company": "ZZ Board Co", "detail": "Found the board: 1 job(s) listed."}
    body = (await client.post("/settings/companies/check", json={"platform": "greenhouse", "slug": "zz-missing"})).json()
    assert body["ok"] is False and "zz-missing" in body["detail"]
    r = await client.post("/settings/companies/check", json={"platform": "bamboo", "slug": "x"})
    assert r.status_code == 422


async def test_record_postings_round_trips(client: AsyncClient) -> None:
    r = await client.patch("/settings", json={"schedule": {"record_postings": True}})
    assert r.status_code == 200, r.text
    assert r.json()["values"]["schedule"]["record_postings"] is True
    assert r.json()["fallback"]["schedule"]["record_postings"] is False
    assert get_settings().ingest_record_postings is True
    r = await client.patch("/settings", json={"schedule": {"record_postings": None}})
    assert r.json()["values"]["schedule"]["record_postings"] is False
    assert get_settings().ingest_record_postings is False


def test_save_postings_appends_new_and_rejected_only(tmp_path) -> None:
    from app.ingest.runner import PostingResult, SourceReport
    from scripts.ingest import save_postings

    rep = SourceReport("sample")
    rep.results = [PostingResult("A", "ZZ Co", "u1", "new", values={"title": "A"}),
                   PostingResult("B", "ZZ Co", "u2", "duplicate")]
    path = save_postings([rep], tmp_path)
    save_postings([rep], tmp_path)
    lines = [json.loads(x) for x in path.read_text().splitlines()]
    assert [x["values"]["title"] for x in lines] == ["A", "A"] and "seen_at" in lines[0]
