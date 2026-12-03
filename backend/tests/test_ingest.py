"""Ingestion foundation: normalising, filtering, dedupe, run records, scheduling, API.

Sources here are fakes; nothing touches the network.
"""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import base_session_factory
from app.core.config import get_settings
from app.ingest import runner
from app.ingest.base import RawPosting
from app.ingest.schedule import next_run_after, run_hours
from app.ingest.sources import REGISTRY
from app.ingest.sources.sample import SampleSource
from app.main import app
from app.models import IngestRun, Job, RemoteScope
from app.services.jobs import dedupe_key, same_role

NOW = datetime.now(timezone.utc)


class FakeSource:
    description = "test source"

    def __init__(self, name: str, postings: list[RawPosting] | Exception) -> None:
        self.name = name
        self.postings = postings
        self.calls = 0

    async def fetch(self, http: httpx.AsyncClient) -> list[RawPosting]:
        self.calls += 1
        if isinstance(self.postings, Exception):
            raise self.postings
        return list(self.postings)


def posting(n: int, **kw) -> RawPosting:
    return RawPosting(
        **{
            "title": f"Engineer {n}",
            "company": "Acme",
            "description": f"<p>Role {n}</p>",
            "url": f"https://example.com/jobs/{n}",
            "external_id": str(n),
            **kw,
        }
    )


@pytest.fixture
def factory(session: AsyncSession):
    @asynccontextmanager
    async def same_session():
        yield session

    return same_session


@pytest.fixture(autouse=True)
def no_retry_wait(monkeypatch):
    async def instant(_):
        return None

    monkeypatch.setattr(runner.asyncio, "sleep", instant)


async def jobs(session: AsyncSession) -> list[Job]:
    return list((await session.scalars(select(Job).order_by(Job.title))).all())


async def runs(session: AsyncSession) -> list[IngestRun]:
    return list((await session.scalars(select(IngestRun).order_by(IngestRun.started_at))).all())


# --- pure helpers ---------------------------------------------------------------------


def test_dedupe_key_ignores_legal_suffixes_and_work_mode() -> None:
    assert dedupe_key("Acme Inc.", "Software Engineer (Remote)") == dedupe_key("ACME", "Software Engineer")
    assert dedupe_key("Acme Ltd", "Software Engineer - Hybrid") == "acme|software engineer"
    assert dedupe_key("Acme", "Senior Software Engineer") != dedupe_key("Acme", "Software Engineer")
    assert dedupe_key("Acme", "C++ Developer") != dedupe_key("Acme", "C Developer")


def test_same_role_allows_a_longer_company_name() -> None:
    key = dedupe_key
    assert same_role(key("M-Kopa", "Senior Backend Engineer"), key("M-KOPA Solar", "Senior Backend Engineer"))
    assert same_role(key("African Management Institute (AMI)", "Data Engineer"),
                     key("African Management Institute", "Data Engineer"))
    assert not same_role(key("M-Kopa", "Senior Backend Engineer"), key("M-Kopa", "Backend Engineer"))
    assert not same_role(key("AB", "Engineer"), key("AB InBev", "Engineer"))  # too short to trust
    assert not same_role(key("Kopa", "Engineer"), key("M-Kopa", "Engineer"))  # a prefix, not a suffix


async def test_the_same_role_under_a_longer_company_name_is_a_duplicate(session, factory) -> None:
    first = FakeSource("fake_a", [posting(1, company="M-Kopa", title="Senior Backend Engineer")])
    await runner.run(factory, [first], trigger="cli")
    second = FakeSource("fake_b", [
        posting(2, company="M-KOPA Solar", title="Senior Backend Engineer"),
        posting(3, company="ZZ Example", title="Data Engineer"),
        posting(4, company="ZZ Example Kenya", title="Data Engineer"),
    ])
    rep = (await runner.run(factory, [second], trigger="cli"))[0]
    assert [(r.company, r.outcome) for r in rep.results] == [
        ("M-KOPA Solar", "duplicate"), ("ZZ Example", "new"), ("ZZ Example Kenya", "duplicate"),
    ]
    assert rep.results[0].reason.startswith("same company and title as a job from fake_a")
    assert rep.results[2].reason == "listed twice in this fetch"


def test_to_job_values_cleans_and_flags() -> None:
    v = runner.to_job_values(
        RawPosting(
            title="  Backend   Engineer ",
            company="Acme",
            description="<p>Build <b>APIs</b></p><ul><li>Python</li></ul>",
            url="https://example.com/j/1?utm_source=x&gh_jid=7",
            location="Remote",
            posted_at=datetime(2026, 11, 1),
        ),
        "fake",
    )
    assert v["title"] == "Backend Engineer"
    assert v["description"] == "Build APIs\n\n- Python"
    assert v["source_url"] == "https://example.com/j/1?gh_jid=7"
    assert v["posted_at"].tzinfo is not None
    assert v["ingest_meta"] == {
        "source": "fake", "raw_location": "Remote",
        "remote_eligible": None, "remote_why": "remote, but it doesn't say from where",
    }
    assert v["remote_scope"] == RemoteScope.unknown

    empty = runner.to_job_values(RawPosting(title="T", company="C", url="not a url"), "fake")
    assert empty["source_url"] is None
    assert empty["ingest_meta"]["needs_description"] is True
    assert empty["description"] == runner.NO_DESCRIPTION

    with pytest.raises(ValueError):
        runner.to_job_values(RawPosting(title=" ", company="C"), "fake")


def test_schedule_runs_at_six_eat_then_every_six_hours() -> None:
    assert run_hours(6, 6) == [0, 6, 12, 18]
    assert run_hours(6, 24) == [6]
    at = lambda h, m=0, d=17: datetime(2026, 11, d, h, m, tzinfo=timezone.utc)  # noqa: E731
    kw = {"first_hour": 6, "every_hours": 6, "utc_offset_hours": 3}
    assert next_run_after(at(2, 59), **kw) == at(3)  # 05:59 EAT -> 06:00 EAT
    assert next_run_after(at(3), **kw) == at(9)  # strictly after
    assert next_run_after(at(22), **kw) == at(3, d=18)  # 01:00 EAT -> 06:00 EAT
    assert next_run_after(at(20, 30), first_hour=6, every_hours=24, utc_offset_hours=3) == at(3, d=18)


# --- the runner -----------------------------------------------------------------------


async def test_run_inserts_dedupes_filters_and_records(session, factory) -> None:
    src = FakeSource(
        "fake",
        [
            posting(1, remote_scope=RemoteScope.worldwide, employment_type="full_time", location="Anywhere"),
            posting(2, title="Engineer 1 (Remote)", company="Acme Inc."),  # same role, other listing
            posting(3, posted_at=NOW - timedelta(days=90)),  # stale
            posting(4, title=""),  # broken
            posting(5, description=""),
        ],
    )
    [rep] = await runner.run(factory, [src], trigger="cli")
    assert [(r.title, r.outcome) for r in rep.results] == [
        ("Engineer 1", "new"),
        ("Engineer 1 (Remote)", "duplicate"),
        ("Engineer 3", "filtered"),
        ("", "error"),
        ("Engineer 5", "new"),
    ]

    j1, j5 = await jobs(session)
    assert (j1.source, j1.external_id, j1.remote_scope, j1.employment_type) == (
        "fake", "1", RemoteScope.worldwide, "full_time",
    )
    assert j1.description == "Role 1" and j1.status.value == "queued"
    assert j1.dedupe_key == "acme|engineer 1"
    assert j5.ingest_meta["needs_description"] is True

    [run] = await runs(session)
    assert (run.source, run.trigger, run.ok) == ("fake", "cli", True)
    assert (run.fetched, run.new, run.duplicate, run.filtered, run.errors) == (5, 2, 1, 1, 1)
    assert run.finished_at is not None and "missing title" in run.error


async def test_second_run_finds_only_duplicates(session, factory) -> None:
    src = FakeSource("fake", [posting(1), posting(2)])
    await runner.run(factory, [src], trigger="cli")
    # Same ids, new URLs: caught by the source id. Same URL from another source: caught by URL.
    again = FakeSource("fake", [posting(1, url="https://example.com/moved/1"), posting(2)])
    other = FakeSource("other", [posting(9, title="Engineer 2", company="Acme", external_id=None)])
    reps = await runner.run(factory, [again, other], trigger="cli")
    assert [r.reason for r in reps[0].results] == ["same source id", "same posting URL"]
    assert reps[1].results[0].reason == "same company and title as a job from fake in the last 30 days"
    assert len(await jobs(session)) == 2


async def test_a_job_added_by_hand_counts_as_a_duplicate(client, session, factory) -> None:
    r = await client.post("/jobs", json={"title": "Engineer 1 - Remote", "company": "ACME Ltd", "description": "x"})
    assert r.status_code == 201
    [rep] = await runner.run(factory, [FakeSource("fake", [posting(1)])], trigger="cli")
    assert rep.results[0].outcome == "duplicate"


async def test_dry_run_writes_nothing(session, factory) -> None:
    [rep] = await runner.run(factory, [FakeSource("fake", [posting(1), posting(1)])], trigger="cli", dry_run=True)
    assert [r.outcome for r in rep.results] == ["new", "duplicate"]
    assert rep.run_id is None
    assert await jobs(session) == [] and await runs(session) == []


async def test_a_failing_source_is_recorded_and_others_still_run(session, factory) -> None:
    broken = FakeSource("broken", httpx.ConnectError("down"))
    ok = FakeSource("fake", [posting(1)])
    reps = await runner.run(factory, [broken, ok], trigger="schedule")
    assert broken.calls == 2  # retried once
    assert reps[0].error == "ConnectError: down" and reps[1].count("new") == 1
    by_source = {r.source: r for r in await runs(session)}
    assert by_source["broken"].ok is False and by_source["broken"].error == "ConnectError: down"
    assert by_source["fake"].ok is True


async def test_claim_refuses_while_a_run_is_in_progress(session, factory) -> None:
    session.add(IngestRun(source="fake", trigger="api"))
    await session.flush()
    with pytest.raises(runner.IngestBusy):
        await runner.claim(factory, [FakeSource("fake", [])], "cli")


async def test_a_stale_unfinished_run_no_longer_blocks(session, factory) -> None:
    session.add(IngestRun(source="fake", trigger="api", started_at=NOW - timedelta(hours=3)))
    await session.flush()
    [run_id] = await runner.claim(factory, [FakeSource("fake", [])], "cli")
    stale = await session.scalar(select(IngestRun).where(IngestRun.id != run_id))
    assert stale.finished_at is not None and stale.error.startswith("interrupted")


async def test_a_restart_closes_its_own_unfinished_runs(session, factory) -> None:
    session.add_all([
        IngestRun(source="a", trigger="schedule"),
        IngestRun(source="b", trigger="schedule"),
        IngestRun(source="c", trigger="api"),
        IngestRun(source="d", trigger="schedule", finished_at=NOW, ok=True),
    ])
    await session.flush()
    assert await runner.recover_interrupted(session, ["schedule"]) == 2  # the worker restarted
    by_source = {r.source: r for r in await runs(session)}
    for name in "ab":
        assert by_source[name].finished_at is not None and by_source[name].ok is False
        assert by_source[name].error == runner.INTERRUPTED
    assert by_source["c"].finished_at is None  # the API's run isn't the worker's to close
    assert by_source["d"].error is None
    assert await runner.recover_interrupted(session, ["api"]) == 1
    [run_id] = await runner.claim(factory, [FakeSource("e", [])], "schedule")
    assert run_id


class HangingSource(FakeSource):
    async def fetch(self, http: httpx.AsyncClient) -> list[RawPosting]:
        self.calls += 1
        await asyncio.Event().wait()  # never returns, like a board that stops answering
        return []


async def test_a_hung_source_times_out_and_the_others_still_run(session, factory, monkeypatch) -> None:
    monkeypatch.setenv("INGEST_SOURCE_TIMEOUT_S", "0.2")
    get_settings.cache_clear()
    hung, ok = HangingSource("hung", []), FakeSource("fake", [posting(1)])
    reps = await runner.run(factory, [hung, ok], trigger="schedule")
    assert reps[0].error == "timed out after 0 s (INGEST_SOURCE_TIMEOUT_S)" and reps[1].count("new") == 1
    by_source = {r.source: r for r in await runs(session)}
    assert by_source["hung"].finished_at is not None and by_source["hung"].ok is False
    assert by_source["fake"].ok is True
    assert not any(r.finished_at is None for r in by_source.values())


async def test_sample_source_reads_its_file() -> None:
    items = await SampleSource().fetch(None)  # type: ignore[arg-type]
    assert len(items) == 4 and all(i.title.startswith("ZZ Sample") for i in items)
    values = [runner.to_job_values(i, "sample") for i in items]
    assert values[0]["dedupe_key"] == values[1]["dedupe_key"]  # the cross-board pair


# --- Day 17: filters, enrich, pacing -------------------------------------------------


async def test_title_and_eligibility_filters(session, factory) -> None:
    src = FakeSource(
        "fake",
        [
            posting(1, title="Account Executive"),
            posting(2, title="Senior Backend Engineer", location="USA Only"),
            posting(3, title="Python Developer", location="EMEA"),
            posting(4, title="Software Engineer", location="Remote"),  # unclear: kept
        ],
    )
    [rep] = await runner.run(factory, [src], trigger="cli", dry_run=True)
    assert [(r.outcome, r.reason) for r in rep.results] == [
        ("filtered", "title has none of the INGEST_TITLE_KEYWORDS"),
        ("filtered", "not open to Kenya: remote only from US"),
        ("new", ""),
        ("new", ""),
    ]
    assert (rep.results[2].remote_scope, rep.results[2].remote_why) == ("region", "remote within EMEA")
    assert rep.results[3].remote_scope == "unknown"


def test_a_source_that_knows_eligibility_overrides_the_classifier() -> None:
    raw = posting(1, location="Cyprus", eligible=True, meta={"eligible_why": "the board says Kenya is fine"})
    meta = runner.to_job_values(raw, "fake")["ingest_meta"]
    assert (meta["remote_eligible"], meta["remote_why"]) == (True, "the board says Kenya is fine")
    assert "eligible_why" not in meta


class EnrichingSource(FakeSource):
    def __init__(self, *a, fail: bool = False, **kw) -> None:
        super().__init__(*a, **kw)
        self.enriched: list[str] = []
        self.fail = fail

    async def enrich(self, http, raw: RawPosting) -> RawPosting:
        self.enriched.append(raw.title)
        if self.fail:
            raise httpx.ReadTimeout("slow")
        desc = "Full text. Must be based in the US." if raw.external_id == "3" else "Full text."
        return RawPosting(**{**raw.__dict__, "description": desc, "meta": {"enriched": True}})


async def test_enrich_runs_only_for_new_postings_and_rechecks(session, factory) -> None:
    await runner.run(factory, [FakeSource("fake", [posting(1)])], trigger="cli")
    src = EnrichingSource("fake", [posting(1), posting(2), posting(3, location="Remote"), posting(4, title="Chef")])
    [rep] = await runner.run(factory, [src], trigger="cli")
    assert src.enriched == ["Engineer 2", "Engineer 3"]  # not the duplicate, not the filtered one
    assert [r.outcome for r in rep.results] == ["duplicate", "new", "filtered", "filtered"]
    assert rep.results[2].reason == 'not open to Kenya: the posting says "Must be based in the US"'
    j2 = next(j for j in await jobs(session) if j.title == "Engineer 2")
    assert j2.description == "Full text." and j2.ingest_meta["enriched"] is True


async def test_enrich_is_skipped_in_dry_runs_and_failures_keep_the_listing(session, factory) -> None:
    src = EnrichingSource("fake", [posting(1)])
    await runner.run(factory, [src], trigger="cli", dry_run=True)
    assert src.enriched == []
    failing = EnrichingSource("fake", [posting(1)], fail=True)
    [rep] = await runner.run(factory, [failing], trigger="cli")
    assert failing.enriched == ["Engineer 1"] and rep.count("new") == 1
    [job] = await jobs(session)
    assert job.description == "Role 1"


async def test_scheduled_runs_respect_min_hours_between_runs(session, factory) -> None:
    now = datetime.now(timezone.utc)
    paced = FakeSource("paced", [posting(1)])
    paced.min_hours_between_runs = 24
    other = FakeSource("fake", [posting(2)])
    session.add(IngestRun(source="paced", trigger="schedule", started_at=now - timedelta(hours=5),
                          finished_at=now - timedelta(hours=5), ok=True))
    await session.flush()
    reps = await runner.run(factory, [paced, other], trigger="schedule")
    assert [r.source for r in reps] == ["fake"] and paced.calls == 0
    # By hand it always runs.
    [rep] = await runner.run(factory, [paced], trigger="cli")
    assert paced.calls == 1 and rep.count("new") == 1
    # A failed run doesn't count, and once the gap has passed it is due again.
    assert await runner.due(factory, [paced], now + timedelta(hours=23, minutes=55)) == [paced]
    assert await runner.due(factory, [paced], now + timedelta(hours=1)) == []


# --- API ------------------------------------------------------------------------------


@pytest.fixture
def fake_registered(monkeypatch, factory):
    src = FakeSource("fake", [posting(1, remote_scope=RemoteScope.onsite, location="Nairobi")])
    monkeypatch.setitem(REGISTRY, "fake", lambda: src)
    app.dependency_overrides[base_session_factory] = lambda: factory
    return src


async def test_api_lists_sources_and_runs_one(client: AsyncClient, session, fake_registered) -> None:
    names = {s["name"]: s for s in (await client.get("/ingest/sources")).json()}
    assert {"sample", "fake"} <= names.keys() and names["sample"]["scheduled"] is False

    r = await client.post("/ingest/run", json={"sources": ["fake"]})
    assert r.status_code == 202, r.text
    assert r.json()["sources"] == ["fake"]

    [run] = (await client.get("/ingest/runs")).json()  # the background task has finished
    assert (run["source"], run["trigger"], run["new"], run["ok"]) == ("fake", "api", 1, True)

    [job] = (await client.get("/jobs")).json()["items"]
    assert (job["source"], job["remote_scope"]) == ("fake", "onsite")
    detail = (await client.get(f"/jobs/{job['id']}")).json()
    score = detail["ingest_meta"].pop("score")
    assert score["total"] == job["prefilter_score"] and score["threshold"] == 0 and len(score["why"]) == 5
    assert detail["ingest_meta"] == {
        "source": "fake", "raw_location": "Nairobi", "remote_eligible": True, "remote_why": "remote from Nairobi",
    }
    assert detail["external_id"] == "1"


async def test_api_rejects_unknown_or_missing_sources(client: AsyncClient, fake_registered) -> None:
    r = await client.post("/ingest/run", json={"sources": ["nope"]})
    assert r.status_code == 422 and "Unknown source 'nope'" in r.json()["detail"]
    r = await client.post("/ingest/run")
    assert r.status_code == 422 and "Settings" in r.json()["detail"]


async def test_api_refuses_a_second_run_while_one_is_going(client: AsyncClient, session, fake_registered) -> None:
    session.add(IngestRun(source="fake", trigger="schedule"))
    await session.flush()
    r = await client.post("/ingest/run", json={"sources": ["fake"]})
    assert r.status_code == 409
    assert await session.scalar(select(func.count(IngestRun.id))) == 1
