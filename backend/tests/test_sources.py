"""Source adapters against recorded responses (tests/fixtures/ingest/, trimmed, contacts scrubbed).

No network: every request goes to `serve`, which answers from the fixtures by host.
"""

import json
from pathlib import Path

import httpx
import pytest

from app.core.config import get_settings
from app.ingest import runner
from app.ingest.sources import REGISTRY
from app.ingest.sources.companies import load_companies
from app.ingest.sources.jobindex import JobIndexError, parse_rpc
from app.models import RemoteScope as S

FIXTURES = Path(__file__).parent / "fixtures" / "ingest"
BY_HOST = {
    "remotive.com": "remotive.json",
    "remoteok.com": "remoteok.json",
    "www.arbeitnow.com": "arbeitnow.json",
    "www.workingnomads.com": "workingnomads.json",
    "boards-api.greenhouse.io": "greenhouse.json",
    "api.lever.co": "lever.json",
    "api.ashbyhq.com": "ashby.json",
    "apply.workable.com": "workable.json",
}


def serve(req: httpx.Request, log: list[httpx.Request] | None = None) -> httpx.Response:
    if log is not None:
        log.append(req)
    host = req.url.host
    if host == "weworkremotely.com":
        return httpx.Response(200, text=(FIXTURES / "weworkremotely.rss").read_text())
    if host == "hn.algolia.com":
        name = "hn_search.json" if "search" in req.url.path else "hn_item.json"
        return httpx.Response(200, json=json.loads((FIXTURES / name).read_text()))
    if host == "jobindex.space":
        if json.loads(req.content)["params"]["name"] == "search_jobs":
            return httpx.Response(
                200, text=(FIXTURES / "jobindex_search.txt").read_text(), headers={"content-type": "text/event-stream"}
            )
        return httpx.Response(200, json=json.loads((FIXTURES / "jobindex_job.json").read_text()))
    if host in BY_HOST:
        return httpx.Response(200, json=json.loads((FIXTURES / BY_HOST[host]).read_text()))
    return httpx.Response(404)


@pytest.fixture
async def http():
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as c:
        yield c


@pytest.fixture
def companies(tmp_path, monkeypatch):
    path = tmp_path / "companies.json"
    path.write_text(json.dumps({
        "greenhouse": ["gitlab"],
        "lever": [{"slug": "leverdemo", "name": "Lever Demo"}],
        "ashby": ["ashby"],
        "workable": ["flosum"],
    }))
    monkeypatch.setenv("INGEST_COMPANIES_FILE", str(path))
    get_settings.cache_clear()
    yield path
    get_settings.cache_clear()


async def fetch(name: str, http) -> list:
    return await REGISTRY[name]().fetch(http)


def values(raw, name: str) -> dict:
    return runner.to_job_values(raw, name)


# --- job boards -----------------------------------------------------------------------


async def test_remotive(http) -> None:
    items = await fetch("remotive", http)
    assert len(items) == 4
    first = items[0]
    assert (first.title, first.company, first.external_id, first.employment_type) == (
        "Tech Lead Full-Stack Rails Engineer", "Mitre Media", "2069746", "full_time",
    )
    assert first.posted_at.tzinfo is not None
    v = values(first, "remotive")
    assert (v["remote_scope"], v["ingest_meta"]["remote_eligible"]) == (S.country, False)
    worldwide = values(items[2], "remotive")
    assert worldwide["remote_scope"] == S.worldwide and worldwide["ingest_meta"]["remote_eligible"] is True


async def test_remoteok_skips_the_legal_notice_and_fixes_mojibake(http) -> None:
    items = await fetch("remoteok", http)
    assert len(items) == 4  # the feed's first item is its terms, not a job
    assert items[0].title == "Software Engineer AI Tooling" and items[0].company == "Supabase"
    assert not any("â" in (i.description or "") + i.title for i in items)
    assert values(items[2], "remoteok")["ingest_meta"]["remote_why"] == "remote only from US"  # "Any State"


async def test_arbeitnow(http) -> None:
    items = await fetch("arbeitnow", http)
    assert len(items) == 4
    by_title = {i.title: i for i in items}
    plancraft = by_title["Senior FP&A Manager (f/m/d)"]
    assert plancraft.remote is True and values(plancraft, "arbeitnow")["ingest_meta"]["remote_eligible"] is False


async def test_workingnomads_reads_timezones(http) -> None:
    items = await fetch("workingnomads", http)
    assert len(items) == 4 and items[1].external_id == "2007977"
    v = values(items[1], "workingnomads")
    assert (v["remote_scope"], v["ingest_meta"]["remote_why"]) == (S.region, "timezones UTC-2 to UTC+4")


async def test_weworkremotely_splits_company_and_title(http) -> None:
    items = await fetch("weworkremotely", http)
    assert len(items) == 4  # the four feeds return the same fixture: deduplicated
    first = items[0]
    assert (first.company, first.title, first.location) == ("Bybit", "Blockchain Risk Control Lead", "Anywhere in the World")
    assert first.url == "https://weworkremotely.com/remote-jobs/bybit-blockchain-risk-control-lead"
    assert values(items[1], "weworkremotely")["ingest_meta"]["remote_eligible"] is True  # EMEA Only
    assert values(items[2], "weworkremotely")["ingest_meta"]["remote_eligible"] is False  # USA Only


async def test_hn_parses_headers_and_skips_closed_and_deleted(http) -> None:
    items = await fetch("hn_hiring", http)
    assert [i.external_id for i in items] == ["50338732", "50338736", "50338768", "50338775", "50338792"]
    sa = items[0]
    assert (sa.company, sa.title, sa.location, sa.remote, sa.employment_type) == (
        "Simple Analytics", "DevOps Engineer", "REMOTE (worldwide, any timezone)", True, "full_time",
    )
    assert sa.url == "https://news.ycombinator.com/item?id=50338732"
    assert sa.meta["hn_thread"].startswith("Ask HN: Who is hiring?")
    assert items[1].title == "Growth Lead & Systems Administrator"  # entities decoded
    assert items[3].company == "Open Education Applications / Neon"
    assert values(items[3], "hn_hiring")["remote_scope"] == S.onsite
    assert items[4].company == "Shepherd"  # "(Series B)" stripped


# --- JobIndex ---------------------------------------------------------------------------


async def test_jobindex_search_then_enrich(http) -> None:
    src = REGISTRY["jobindex"]()
    items = await src.fetch(http)
    # one search per term, all returning the fixture: each job once
    assert [i.external_id for i in items] == ["5297883", "3055220", "4904820"]
    gcore = items[2]
    v = values(gcore, "jobindex")
    assert v["ingest_meta"]["remote_eligible"] is True  # the search asked for applicant_country=KE
    assert v["ingest_meta"]["remote_why"] == "JobIndex: open to applicants in Kenya"
    assert v["ingest_meta"]["needs_description"] is True

    full = values(await src.enrich(http, gcore), "jobindex")
    assert full["description"].startswith("Company Description") and len(full["description"]) > len(v["description"])
    assert "needs_description" not in full["ingest_meta"]
    assert full["ingest_meta"]["platform"] == "smartrecruiters"


async def test_jobindex_drops_the_same_role_listed_under_other_ids(http, monkeypatch) -> None:
    monkeypatch.setenv("INGEST_SEARCH_TERMS", "python")
    get_settings.cache_clear()
    data = json.loads((FIXTURES / "jobindex_search.txt").read_text().split("data: ", 1)[1])
    rows = data["result"]["structuredContent"]["data"]["data"]
    rows.append({**rows[2], "id": 1, "apply_url": "https://example.com/other"})  # same company and title
    rows.append({**rows[0], "id": 2, "title": "Another role"})  # same apply link

    async def handler(req):
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": data["result"]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        items = await REGISTRY["jobindex"]().fetch(c)
    get_settings.cache_clear()
    assert [i.external_id for i in items] == ["5297883", "3055220", "4904820"]


async def test_jobindex_kenya_searches_by_location_and_reads_the_work_mode(monkeypatch) -> None:
    monkeypatch.setenv("INGEST_SEARCH_TERMS", "software engineer")
    get_settings.cache_clear()
    data = json.loads((FIXTURES / "jobindex_search.txt").read_text().split("data: ", 1)[1])
    base = data["result"]["structuredContent"]["data"]["data"][0]
    # The shapes a live `location=Kenya` search returned on 2026-11-18.
    rows = [
        {**base, "id": 11, "title": "Software Engineer (PHP/Laravel)", "company": "ZZ Data",
         "apply_url": "https://example.com/11", "location": "Nairobi, Nairobi County, Kenya", "remote": "hybrid"},
        {**base, "id": 12, "title": "Senior Software Engineer", "company": "ZZ Insurance",
         "apply_url": "https://example.com/12", "location": "Nairobi, Kenya", "remote": None},
        {**base, "id": 13, "title": "Software Engineer - AI Tooling", "company": "ZZ Remote",
         "apply_url": "https://example.com/13", "location": "Kenya", "remote": "remote"},
        {**base, "id": 14, "title": "Solution Architect", "company": "ZZ Telecom", "apply_url": "https://example.com/14",
         "location": "Lagos, Lagos, Nigeria; Nairobi, Nairobi, Kenya; Riyadh, Saudi Arabia", "remote": "onsite"},
    ]
    data["result"]["structuredContent"]["data"]["data"] = rows
    sent: list[dict] = []

    async def handler(req):
        sent.append(json.loads(req.content)["params"]["arguments"])
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": data["result"]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        items = await REGISTRY["jobindex_kenya"]().fetch(c)
    get_settings.cache_clear()
    assert sent[0]["location"] == "Kenya" and "remote" not in sent[0] and "applicant_country" not in sent[0]
    why = {i.external_id: values(i, "jobindex_kenya")["ingest_meta"] for i in items}
    assert why["11"]["remote_why"] == "hybrid in Kenya" and why["11"]["remote_eligible"] is True
    assert why["12"]["remote_why"] == "on-site in Kenya" and why["12"]["work_mode"] == "not stated"
    assert why["13"]["remote_why"] == "remote from Kenya"
    assert why["14"]["remote_why"] == "on-site in Kenya"  # one of several offices
    assert values(items[1], "jobindex_kenya")["remote_scope"] == S.onsite


async def test_jobindex_retries_a_failed_search_once(monkeypatch) -> None:
    from app.ingest.sources import jobindex

    monkeypatch.setattr(jobindex, "RETRY_PAUSE_S", 0)
    monkeypatch.setenv("INGEST_SEARCH_TERMS", "python")
    get_settings.cache_clear()
    data = json.loads((FIXTURES / "jobindex_search.txt").read_text().split("data: ", 1)[1])
    calls = 0

    async def handler(req):
        nonlocal calls
        calls += 1
        if calls == 1:
            busy = {"isError": True, "content": [{"type": "text", "text": "Please retry."}]}
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": busy})
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": data["result"]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        items = await REGISTRY["jobindex"]().fetch(c)
    get_settings.cache_clear()
    assert calls == 2 and len(items) == 3


def test_jobindex_errors_are_raised() -> None:
    req = httpx.Request("POST", "https://jobindex.space/api/v1/mcp")
    err = httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "error": {"message": "rate limited"}}, request=req)
    with pytest.raises(JobIndexError, match="rate limited"):
        parse_rpc(err)
    tool = {"isError": True, "content": [{"type": "text", "text": "bad args"}]}
    with pytest.raises(JobIndexError, match="bad args"):
        parse_rpc(httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": tool}, request=req))


# --- company boards ---------------------------------------------------------------------


async def test_no_companies_file_means_nothing_to_fetch(http, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("INGEST_COMPANIES_FILE", str(tmp_path / "missing.json"))
    get_settings.cache_clear()
    try:
        assert await fetch("greenhouse", http) == []
    finally:
        get_settings.cache_clear()


def test_companies_file_entries(companies) -> None:
    assert load_companies("greenhouse") == [{"slug": "gitlab", "name": "Gitlab"}]
    assert load_companies("lever") == [{"slug": "leverdemo", "name": "Lever Demo"}]
    assert load_companies("nope") == []


async def test_greenhouse(http, companies) -> None:
    items = await fetch("greenhouse", http)
    assert len(items) == 4
    first = items[0]
    assert (first.title, first.company, first.external_id) == ("Backend Engineer, GitLab Orbit", "GitLab", "8771512002")
    assert "<" not in values(first, "greenhouse")["description"]  # HTML unescaped, then flattened
    assert values(first, "greenhouse")["ingest_meta"]["remote_why"] == "remote only from US, Canada"


async def test_lever(http, companies) -> None:
    items = await fetch("lever", http)
    assert len(items) == 3 and items[0].company == "Lever Demo"
    assert items[1].location == "Houston, TX" and items[1].employment_type == "full_time"
    assert values(items[1], "lever")["remote_scope"] == S.onsite


async def test_ashby(http, companies) -> None:
    items = await fetch("ashby", http)
    assert len(items) == 4
    assert items[0].title == "Engineering Manager - EU" and "European Union" in items[0].location
    assert values(items[2], "ashby")["ingest_meta"]["remote_why"] == "the title says Canada"


async def test_workable(http, companies) -> None:
    items = await fetch("workable", http)
    assert len(items) == 4 and items[0].company == "Flosum"
    assert items[0].url == "https://apply.workable.com/j/4D9BCF0EBC"
    assert values(items[0], "workable")["ingest_meta"]["remote_eligible"] is False  # (Belarus)


async def test_one_company_failing_doesnt_lose_the_others(companies) -> None:
    companies.write_text(json.dumps({"greenhouse": ["gitlab", "gone"]}))

    def handler(req):
        return httpx.Response(404) if "/gone/" in req.url.path else serve(req)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        assert len(await fetch("greenhouse", c)) == 4
        companies.write_text(json.dumps({"greenhouse": ["gone"]}))
        with pytest.raises(httpx.HTTPStatusError):
            await fetch("greenhouse", c)
